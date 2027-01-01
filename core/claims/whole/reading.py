from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from core.claims.whole import checked
from core.claims.whole.answer import Cut, loads
from core.claims.whole.claim import _COMMON, _WORD, Claim, Read, as_dict, span_of, unquoted
from core.claims.whole.dates import Day
from core.claims.whole.document import Doc, shown
from core.claims.whole.marks import _MANY, _SAYS_OPEN, loose
from core.claims.whole.names import held_by, taken
from core.claims.whole.requests import laid_out, parts_of, prompt, sheet, whose_part, write_request
from core.claims.whole.sources import otherwise, readers, rests_elsewhere, told_as
from core.claims.whole.state import _HARD, State
from core.claims.whole.who import same
from core.claims.whole.words import fold

# What one writing call answers for: this much text or this many claims expected, about five pages.
WRITE = (9_000, 75)


CHECK = (4_800, 40)  # ... and one checking call


ROUNDS = 4  # of checking after the writing, at most; the later ones are small


STEPS = 8  # calls one after another, at most, second askings included


ALONE = 90  # claims one reader reads by themselves


AGAIN = (
    "An earlier answer to this could not be read to its end. "
    "Answer in full, as one JSON object and nothing else.\n"
)


Put = Callable[[dict[str, str]], Mapping[str, str | None]]  # requests by name -> the raw answers


class Desk:
    """Requests out, answers in. `put` sends the requests of one round, which do not depend on each
    other, and gives back what came for each; None is no answer. A request whose answer cannot be
    read is put once more; after that its part counts as unread."""

    def __init__(self, put: Put):
        self._put = put
        self._sent: dict[str, str] = {}
        self.steps = 0  # calls one after another so far

    def _ask(self, requests: dict[str, str]) -> dict[str, Any]:
        self._sent |= requests
        raw = self._put(requests)
        read = {n: loads(raw.get(n) or "") for n in requests}
        return {n: x if isinstance(x, (dict, list)) and x else None for n, x in read.items()}

    def ask(self, requests: dict[str, str]) -> dict[str, Any]:
        """The answers to these requests, None for one that stays unread. The reading of claims by
        themselves only helps the next reader, and is not put twice."""
        self.steps += 1
        got = self._ask(requests)
        again = {
            f"{n}-again": requests[n].rstrip() + "\n\n" + AGAIN
            for n, x in got.items()
            if x is None and "-alone-" not in n
        }
        if again and self.steps < STEPS:
            self.steps += 1
            for n, x in self._ask(again).items():
                got[n.removesuffix("-again")] = x
        return got

    def sent(self, name: str) -> str:
        return self._sent[name]


READ_ONCE = "read once only"  # the claims step names these paragraphs (ui/setup_claims.py)
_AS = {"day": "date", "who": "person", "number": "number"}


def _shared(text: str, words: str, own: str) -> str:
    """The claim's words that stand in the place and not in its own paragraph: the longest run of
    them."""
    there, mine = ({w.lower() for w in _WORD.findall(fold(t))} for t in (words, own))
    runs: list[list[re.Match]] = [[]]
    for m in _WORD.finditer(text):
        w = fold(m[0]).lower()
        if w in there and (w not in mine or runs[-1]):
            runs[-1].append(m)
        elif runs[-1]:
            runs.append([])

    def new(run: list) -> list:
        return [m for m in run if (w := fold(m[0]).lower()) not in mine and w not in _COMMON]

    best = max(runs, key=lambda r: len(new(r)))
    return text[new(best)[0].start() : new(best)[-1].end()] if new(best) else ""


def taken_from(doc: Doc, c: Claim, places: list[dict]) -> list[dict]:
    """The facts a kept claim has from other paragraphs, for the app to show: the place and its
    words, what it gives, the fact as the claim has it, and whether two readers agreed on it. A
    day, a person, a phone, a number or an account is agreed when two readers, each for himself,
    read the same; anything else when a second reader has passed the claim."""
    facts, out, passed = taken(doc, c), [], bool(c.ok_by - {c.author})
    for x in places:
        here = [f for f in facts if held_by(f, x["words"])] or [
            f
            for f in facts
            if x["gives"] == "date"
            and isinstance(f, Day)
            and not any(held_by(f, y["words"]) for y in places)
        ]
        new = [f for f in here if not any(same(f, g) for g, _ in out if g)]
        out += [
            (
                f,
                {
                    **x,
                    "gives": _AS.get(f.kind, "other"),
                    "fact": " ".join(c.text[f.s : f.e].split()),
                    "agreed": len(readers(c, f, True)) > 1 and not otherwise(c, f),
                },
            )
            for k, f in enumerate(new)
            if not any(same(f, g) for g in new[:k])
        ]
        if not new:
            fact = _shared(c.text, x["words"], doc.entries[c.p].text)
            out.append(
                (
                    None,
                    {
                        **x,
                        "fact": fact,
                        "agreed": all(
                            len(readers(c, f, True)) > 1 and not otherwise(c, f) for f in here
                        )
                        if here
                        else passed,
                    },
                )
            )
    return [o for _, o in out]


def as_answer(x) -> dict:
    return x if isinstance(x, dict) else {"entries": x}


@dataclass
class Reading:
    """What came of one document. Every line of it ends in a claim, in `ask` or in `apart`."""

    claims: list[dict] = field(default_factory=list)
    ask: list[dict] = field(default_factory=list)  # what the examiner has to look at himself
    apart: list[dict] = field(default_factory=list)  # lines with nothing about phone evidence
    dropped: list[dict] = field(default_factory=list)  # claims thrown out, and why


def read(doc: Doc, put: Put) -> Reading:
    """Every claim of the document, by as many calls as `put` is asked for."""
    if not doc.order:
        return Reading()
    st, desk = State(doc), Desk(put)
    parts = parts_of(doc, WRITE)

    # 1. every claim of the document; what an answer that broke off leaves blank is asked for once
    # more
    names = {f"1-write-{k}": part for k, part in enumerate(parts, 1)}
    for _ in range(2):
        got = desk.ask({n: write_request(st, p) for n, p in names.items()}) if names else {}
        rest = {}
        for n, part in names.items():
            if got[n] is None:
                st.unread.append(
                    (
                        [i for i in part if not n.endswith("-rest") or st.blank(i)],
                        "the reading that writes its claims gave no answer that could be read",
                    )
                )
                continue
            st.written(as_answer(got[n]), n, set(part))
            blank = [i for i in part if st.blank(i)]
            if len(blank) >= 3 or blank and isinstance(got[n], Cut):
                rest[f"{n}-rest"] = blank
        names = rest

    doc.called = tuple(x.words for x in st.places if x.gives == "person")
    doc.somebody, doc.whos = {}, {}
    for c in st.live():  # what each claim takes from elsewhere, now that every person is known
        c.reads = [Read(c.author, f, f) for f in taken(doc, c)]

    lost = {i for part, _ in st.unread for i in part}
    halves = [p for p in ([i for i in part if i not in lost] for part in parts_of(doc, CHECK)) if p]

    # 2. three readers who did not write the list, at the same time: one checks each claim against
    # the document and
    # reads the borrowed days himself, one accounts for each fact of each sentence, one reads each
    # claim by itself
    # 3. one reader checks what they changed and goes through the whole once more; 4.-5. what is
    # then still open
    for st.turn in range(2, 2 + ROUNDS):
        r, todo, asks = st.turn, {}, {}
        for k, part in enumerate(halves, 1):
            if r > 3:
                part = [i for i in part if any(st.needs(c) for c in st.live(i))]
            if not part:
                continue
            for name, judge in (("facts", True), ("gaps", False)) if r == 2 else (("check", True),):
                body, masks = sheet(st, part, judge)
                todo[f"{r}-{name}-{k}"] = prompt(
                    name, document=laid_out(st, part, body), part=whose_part(doc, part)
                )
                asks[f"{r}-{name}-{k}"] = (part, masks)
        fresh = [c for c in st.live() if not c.read_alone] if r < 1 + ROUNDS else []
        fresh.sort(
            key=lambda c: (c.n * 7919 % 1009, c.n)
        )  # out of order, so that no claim explains the next
        alone = {
            f"{r}-alone-{k // ALONE + 1}": {c.n: c.text for c in fresh[k : k + ALONE]}
            for k in range(0, len(fresh), ALONE)
        }
        if not todo or desk.steps >= STEPS:
            break
        todo |= {
            n: prompt("alone", claims="\n".join(f"#{k} {t}" for k, t in x.items()))
            for n, x in alone.items()
        }
        got = desk.ask(todo)
        st.missed = {}
        for name in sorted(asks, key=lambda n: ("gaps" in n, n)):
            part, masks = asks[name]
            masks = {
                k: m for k, m in masks.items() if f"⟦{k}⟧" in desk.sent(name)
            }  # a request of an older day hid less
            if got[name] is not None:
                st.checked(as_answer(got[name]), name, set(part), masks)
                st.second |= set(part) if "gaps" not in name else set()
        for name, x in alone.items():
            st.alone(as_answer(got[name] or {}), x)
    return finish(st)


def finish(st: State) -> Reading:
    doc, ask = st.doc, []
    lost = {i for part, _ in st.unread for i in part}
    once = {i for i in doc.order if i not in lost and i not in st.second and st.live(i)}

    def say(i: int, words: str, what: str) -> None:
        if not any(x["paragraph"] == i and x["what"] == what and x["words"] == words for x in ask):
            ask.append({"paragraph": i, "words": words, "what": what})

    def words(c: Claim) -> str:
        return shown(span_of(doc, c), doc.entries[c.p].rows)

    keep: list[Claim] = []
    once_read: set[int] = set()
    for c in st.live():
        why = st.needs(c, soft=False)
        for a, b in {
            (told_as(r.of), told_as(r.got)): None
            for r in c.reads
            if r.alone and (r.got is None or not same(r.of, r.got))
        }:
            if not any(x["paragraph"] == c.p and a in x["what"] and b in x["what"] for x in ask):
                say(
                    c.p,
                    words(c),
                    f"readers do not agree on what is meant here: one read {a}, another {b}. No "
                    f"claim says either",
                )
        if c.p in once:  # nobody could check it: only what stands in its own words is kept
            why = [w for w in why if not w.startswith("no second reader")]
        if why and c.n in st.good and (c.before is None or not _HARD.search(c.before[1])):
            c, why = st.good[c.n], []
        if why == [
            "no second reader has passed it"
        ]:  # each fact from elsewhere was read twice; only the wording was not
            once_read.add(c.n)
            why = []
        if not why:
            keep.append(c)
            continue
        st.dropped.append({**as_dict(c, doc), "dropped": why})
        say(c.p, words(c), "a claim from these words was held back: " + "; ".join(why))
    kept, gone = checked.kept(
        [
            {**as_dict(c, doc), "n": c.n}
            for c in sorted(keep, key=lambda c: (doc.order.index(c.p), c.pieces, c.n))
        ],
        doc.texts,
    )
    for g in gone:
        st.dropped.append({k: v for k, v in g.items() if k != "n"})
        if g["dropped"] != ["duplicate"]:
            say(
                g["paragraph"],
                shown(g["span"], doc.entries[g["paragraph"]].rows),
                "a claim from these words was held back: " + "; ".join(g["dropped"]),
            )
    mine = {c.n: c for c in keep}
    for o in kept:
        c = mine[o.pop("n")]
        o["borrowed"] = taken_from(doc, c, o["from"])
        if rest := rests_elsewhere(o):
            o["moved"] = [o["moved"][0] if o["moved"] else o["type"], rest]
            o["type"] = "event"
        o["marks"] = [
            *c.marks,
            *(f"a reader who held only this claim could not tell: {x}" for x in c.told),
            *(
                ["one reader only has read this wording: check it against its lines"]
                if c.n in once_read
                else []
            ),
        ]
        for x in c.told or [f"which ones “{g}” are" for g in loose(c.text)[:1]]:
            say(c.p, words(c), f"a reader who held only the claim could not tell: {x}")
        if (
            _SAYS_OPEN.search(unquoted(c.text))
            and re.search(rf"\b{_MANY}\b", c.text, re.I)
            and not any(i == c.p for i, _, _ in st.open)
        ):
            say(
                c.p, words(c), "the document leaves open which ones it means, and the claim says so"
            )
    st.claims = {c.n: c for c in keep}

    for i, ks, what in st.open:
        e = doc.entries[i]
        say(i, " ".join(shown(e.piece(k), e.rows) for k in ks) or shown(e.text, e.rows)[:300], what)
    for part, why in st.unread:
        for i in part:
            say(i, shown(doc.entries[i].text, doc.entries[i].rows)[:300], f"unread: {why}")
    for i in sorted(once, key=doc.order.index):
        say(
            i,
            shown(doc.entries[i].text, doc.entries[i].rows)[:300],
            f"{READ_ONCE}: the readings that check its claims gave no answer that could be read",
        )
    for i in doc.order:
        if i in lost:
            continue
        e = doc.entries[i]
        for k in st.silent(i):
            say(
                i,
                shown(e.piece(k), e.rows),
                "no claim was made from these words, and no reader said why",
            )
        missing = defaultdict(list)
        for k, w in st.unsaid(i):
            missing[k].append(w)
        for k, ws in missing.items():
            say(i, shown(e.piece(k), e.rows), "no claim gives " + ", ".join(f"“{w}”" for w in ws))

    for i in (
        doc.order
    ):  # what is left are headings and marks: they are listed too, so that every line is somewhere
        e = doc.entries[i]
        for k in st.unplaced(i) if i not in lost else []:
            if st.bare(shown(e.piece(k))) and not any(
                x["paragraph"] == i and shown(e.piece(k), e.rows) in x["words"] for x in ask
            ):
                st.apart[i, k] = "a heading or a mark"
    apart = []
    for (i, k), why in sorted(st.apart.items(), key=lambda x: (doc.order.index(x[0][0]), x[0][1])):
        if not st.told(i, k) and re.search(r"[^\W_]", doc.entries[i].piece(k)):
            apart.append(
                {
                    "paragraph": i,
                    "words": shown(doc.entries[i].piece(k), doc.entries[i].rows),
                    "why": why,
                }
            )
    return Reading(kept, ask, apart, st.dropped)

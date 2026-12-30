"""The whole-document reader from the first request to the finished list (core/claims/whole/), with
readers made of a few rules in place of the model: each knows the right wording of every claim of a
made-up affidavit, reads each hidden fact from it, and gets wrong what a test tells it to."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core.claims.whole import requests
from core.claims.whole.document import Doc
from core.claims.whole.halves import joined
from core.claims.whole.reading import read
from core.claims.whole.sources import rests_elsewhere
from core.contracts import GovDocParagraph
from core.ingest.govdoc import CutEnds

TEXTS = [
    "AFFIDAVIT OF DETECTIVE RUTH SOLE",
    "On April 4, 2025, officers arrested DARNELL PIKE and OWEN TRASK. A black Samsung, 312-555-0110 (“PHONE 1”), was taken from PIKE. A silver iPhone, 312-555-0145 (“PHONE 2”), was taken from TRASK.",
    "On April 7, 2025, PIKE was interviewed at the station. TRASK was interviewed the day after.",
    "He gave the code that unlocked the phone, and it was copied that afternoon.",
    "Messages of April 3, 2025. The copy holds a Signal chat with a contact saved as “Bishop.” The number behind “Bishop” is 312-555-0177.",
    "At 9:14 p.m. Eastern a message came in, “bring it round back.” At 9:16 p.m. Eastern he answered, “ten minutes.”",
    "I believe “it” is the stolen generator.",
    "The number called the phone twice that night, at 9:40 p.m. and at 9:52 p.m.",
    "Taken together, the messages show that PIKE took his orders from “Bishop.”",
    "On May 1, 2025 the carrier answered my warrant. Its records list 312-555-0177 to a prepaid account without a name.",
    "The phones are kept in the evidence room of the 4th District under seal 88120.",
]
RIGHT = [  # entry, sentences, type, text, places, the same without what "he", "the phone" ... stand for
    (
        2,
        [1, 2],
        "event",
        "A black Samsung, 312-555-0110 (“PHONE 1”), was taken from DARNELL PIKE on April 4, 2025.",
        [],
        None,
    ),
    (
        2,
        [1, 3],
        "event",
        "A silver iPhone, 312-555-0145 (“PHONE 2”), was taken from OWEN TRASK on April 4, 2025.",
        [],
        None,
    ),
    (
        4,
        [1],
        "event",
        "DARNELL PIKE gave the code that unlocked PHONE 1 on April 7, 2025.",
        [
            ("P3.1", "On April 7, 2025, PIKE was interviewed", "person"),
            ("P2.2", "“PHONE 1”", "other"),
        ],
        "“He” gave the code that unlocked “the phone”; the affidavit does not settle who, which phone or on which day.",
    ),
    (
        5,
        [1, 2],
        "identity",
        "PHONE 1 holds a Signal chat with a contact saved as “Bishop”, with messages of April 3, 2025.",
        [("P2.2", "“PHONE 1”", "other")],
        "The phone that was copied holds a Signal chat with a contact saved as “Bishop”, with messages of April 3, 2025; the affidavit does not settle which phone.",
    ),
    (
        5,
        [3],
        "identity",
        "The number behind the contact saved as “Bishop” is 312-555-0177.",
        [],
        None,
    ),
    (
        6,
        [1],
        "communication",
        "At 9:14 p.m. Eastern on April 3, 2025, “Bishop” (312-555-0177) sent PHONE 1 a Signal message, “bring it round back.”",
        [
            ("P5.1", "Messages of April 3, 2025", "date"),
            ("P5.2", "a Signal chat with a contact saved as “Bishop.”", "person"),
            ("P5.3", "312-555-0177", "number"),
            ("P2.2", "“PHONE 1”", "other"),
        ],
        "At 9:14 p.m. Eastern a Signal message came in, “bring it round back”; the affidavit does not settle in which chat, on which phone or on which day.",
    ),
    (
        6,
        [2],
        "communication",
        "At 9:16 p.m. Eastern on April 3, 2025, PHONE 1 answered “Bishop” (312-555-0177) by Signal message, “ten minutes.”",
        [
            ("P5.1", "Messages of April 3, 2025", "date"),
            ("P5.2", "a Signal chat with a contact saved as “Bishop.”", "person"),
            ("P5.3", "312-555-0177", "number"),
            ("P2.2", "“PHONE 1”", "other"),
        ],
        "At 9:16 p.m. Eastern “he” answered the message by Signal, “ten minutes”; the affidavit does not settle who, on which phone or on which day.",
    ),
    (
        7,
        [1],
        "content_meaning",
        "Det. Sole believes that “it” in the Signal message “bring it round back”, sent at 9:14 p.m. Eastern on April 3, 2025, is the stolen generator.",
        [
            ("P6.1", "At 9:14 p.m. Eastern a message came in, “bring it round back.”", "record"),
            ("P5.1", "Messages of April 3, 2025", "date"),
            ("P5.2", "Signal chat", "app"),
            ("P1.1", "DETECTIVE RUTH SOLE", "person"),
        ],
        "Det. Sole believes that “it” in the Signal message “bring it round back”, sent at 9:14 p.m. Eastern, is the stolen generator; the affidavit does not settle the day.",
    ),
    (
        8,
        [1],
        "count",
        "312-555-0177 called PHONE 1 twice on the night of April 3, 2025, at 9:40 p.m. and at 9:52 p.m.",
        [
            ("P5.3", "312-555-0177", "number"),
            ("P5.1", "Messages of April 3, 2025", "date"),
            ("P2.2", "“PHONE 1”", "other"),
        ],
        "A number called one of the phones twice in one night, at 9:40 p.m. and at 9:52 p.m.; the affidavit does not settle which number, which phone or which night.",
    ),
    (
        9,
        [1],
        "role",
        "Taken together, the Signal messages between PHONE 1 and “Bishop” of April 3, 2025 show Det. Sole that PIKE took his orders from “Bishop.”",
        [
            ("P5.1", "Messages of April 3, 2025", "date"),
            ("P5.2", "Signal chat", "app"),
            ("P2.2", "“PHONE 1”", "other"),
            ("P1.1", "DETECTIVE RUTH SOLE", "person"),
        ],
        "Taken together, “the messages” show Det. Sole that PIKE took his orders from “Bishop”; the affidavit does not say which messages it means.",
    ),
    (
        10,
        [1, 2],
        "identity",
        "The carrier's records, received on May 1, 2025, list 312-555-0177 to a prepaid account without a name.",
        [],
        None,
    ),
]
APART = {1: "heading", 3: "interviews", 11: "safekeeping"}

LINE = re.compile(r"^  #(\d+)(\?)? \((\w+); (\d+)\.([\d,]+)\) (.*)$", re.M)
MARK = re.compile(r"⟦(\d+(?:[a-z]+|-[a-z]+(?:-\d+)?))⟧")
LIST = "THE DOCUMENT WITH THE LIST"


@pytest.fixture(autouse=True)
def drafts(monkeypatch):
    """The prompts as drafted; no signed ones are there yet."""
    drafted = Path(__file__).parent.parent / "docs" / "prompts" / "whole"
    monkeypatch.setattr(requests, "PROMPTS", drafted)


def cites(places) -> list[dict]:
    return [{"at": a, "words": w, "gives": g} for a, w, g in places]


def first_list(change: dict[str, str]) -> dict:
    es: dict[int, dict] = {p: {"p": f"P{p}", "apart": why} for p, why in APART.items()}
    for p, s, kind, text, places, _ in RIGHT:
        new = {"s": s, "type": kind, "text": change.get(text, text), "from": cites(places)}
        es.setdefault(p, {"p": f"P{p}", "claims": []})["claims"].append(new)
    return {"places": [], "entries": [es[p] for p in sorted(es)]}


def listed(request: str) -> list[tuple[int, bool, int, set[int], str]]:
    return [
        (int(n), bool(q), int(p), {int(x) for x in s.split(",")}, t.split(" ⟵ ")[0])
        for n, q, _, p, s, t in LINE.findall(request.split(LIST, 1)[1])
    ]


def truth(text: str, p: int, s: set[int]) -> dict[str, str]:
    """What the marks of a claim stand for, from the right wording."""
    keys = MARK.findall(text)
    for q, r, _, right, *_ in RIGHT:
        if q == p and s & set(r):
            parts = enumerate(re.split(r"(⟦[^⟧]+⟧)", text))
            pattern = "".join("(.+?)" if k % 2 else re.escape(x) for k, x in parts)
            if m := re.fullmatch(pattern, right):
                return dict(zip(keys, m.groups(), strict=True))
            named = {"who": "PIKE", "phone": "PHONE 1", "number": "312-555-0177"}
            day = "April 7, 2025" if p == 4 else "April 3, 2025"
            return {k: named.get(k.partition("-")[2].split("-")[0], day) for k in keys}
    return {}


class Readers:
    """`write` changes the first list; `facts`, `check` and `later` are what the second, the third
    and the later readers make of a mark in place of the truth (None: they pass it over)."""

    def __init__(self, write=None, facts=None, check=None, later=None, **how):
        self.write, self.how = write or {}, how
        self.wrong = {"2": facts or {}, "3": check or {}}
        self.later = later or {}
        self.rounds, self.leaks = 0, []

    def __call__(self, asked: dict[str, str]) -> dict[str, str]:
        self.rounds += 1
        return {name: json.dumps(self.answer(name, r)) for name, r in asked.items()}

    def answer(self, name: str, request: str) -> object:
        if name in self.how.get("broken", ()):
            return "I cannot"
        kind = name.split("-")[1]
        if kind == "write":
            return first_list(self.write)
        if kind == "alone":
            flag = self.how.get("flag")
            lines = re.findall(r"^#(\d+) (.*)$", request, re.M)
            return {
                "unclear": [
                    {"n": int(n), "what": flag[1]} for n, t in lines if flag and flag[0] in t
                ]
            }
        if kind == "gaps":
            return {"entries": self.how.get("gaps", lambda r: [])(request)}
        self.leaks += leaked(request)
        return self.judge(request, self.wrong.get(name[0], self.later))

    def judge(self, request: str, wrong: dict) -> dict:
        es: dict[int, dict] = {}
        for n, open_, p, s, text in listed(request):
            e = es.setdefault(p, {"p": f"P{p}", "marks": {}, "ok": [], "fix": [], "open": []})
            e["marks"] |= truth(text, p, s)
            under = re.search(
                rf"^  #{n}\?? .*\n((?:      .*\n?)*)", request.split(LIST, 1)[1], re.M
            )
            if "cannot stay" in under[1] and not self.how.get("stubborn"):
                neutral = next(x[5] for x in RIGHT if x[0] == p and s & set(x[1]))
                e["fix"].append({"n": n, "why": "who", "text": self.how.get("naughty") or neutral})
                e["open"].append({"s": sorted(s), "what": "who or which is meant"})
            elif open_:
                e["ok"].append(n)
        for e in es.values():
            read_ = e["marks"] | {k: v for k, v in wrong.items() if k in e["marks"]}
            e["marks"] = [{"mark": k, "is": v} for k, v in read_.items() if v is not None]
        return {"entries": list(es.values())}


def leaked(request: str) -> list[tuple]:
    """A hidden name or day that a line of the list under the same entry gives away."""
    out = []
    for block in re.split(r"\n(?=\[P\d+\])", request.split(LIST, 1)[1].split("END OF THE LIST")[0]):
        lines = block.split("\n")
        own = " ".join(x for x in lines if not x.startswith("  "))
        for _, _, p, s, text in listed(LIST + block):
            for k, v in truth(text, p, s).items():
                word = v.split()[-1] if "-who" in k else v
                seen = [x for x in lines if x.startswith("  ") and "must change" not in x]
                there = [x for x in seen if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", x)]
                out += [(p, k, x) for x in there if word not in own]
    return out


def run(**how):
    readers = Readers(**how)
    doc = Doc({"paragraphs": [{"i": i, "page": 1, "text": t} for i, t in enumerate(TEXTS, 1)]})
    return readers, read(doc, readers)


def texts(got, p: int) -> str:
    return " ".join(c["text"] for c in got.claims if c["paragraph"] == p)


def asked(got, p: int) -> list[str]:
    return [x["what"] for x in got.ask if x["paragraph"] == p]


def claim(start: str) -> str:
    return next(x[3] for x in RIGHT if x[3].startswith(start))


GAVE, CALLED = claim("DARNELL PIKE gave"), claim("312-555-0177 called")


def test_a_list_without_a_fault_is_kept_as_written_and_every_borrowed_fact_was_read_twice():
    readers, got = run()
    assert [c["text"] for c in got.claims] == [x[3] for x in RIGHT]
    assert (readers.rounds, got.ask, got.dropped, readers.leaks) == (3, [], [], [])
    borrowed = [b for c in got.claims for b in c["borrowed"]]
    assert borrowed and all(b["agreed"] for b in borrowed)
    of = next(c for c in got.claims if c["paragraph"] == 4)["borrowed"]
    assert {(b["gives"], b["fact"]) for b in of} >= {
        ("date", "April 7, 2025"),
        ("other", "PHONE 1"),
    }


def test_every_line_ends_in_a_claim_in_the_questions_or_set_apart():
    _, got = run()
    assert {x["paragraph"] for x in got.apart} == {1, 3, 11}
    assert {c["paragraph"] for c in got.claims} == set(range(1, 12)) - {1, 3, 11}


@pytest.mark.parametrize(
    ("right", "a", "b", "p"),
    [
        (GAVE, "DARNELL PIKE", "OWEN TRASK", 4),
        (GAVE, "PHONE 1", "PHONE 2", 4),
        (GAVE, "April 7, 2025", "April 4, 2025", 4),
        (CALLED, "312-555-0177", "312-555-0145", 8),
    ],
)
def test_a_wrong_person_phone_day_or_number_is_found_by_a_reader_it_was_hidden_from(right, a, b, p):
    readers, got = run(write={right: right.replace(a, b)})
    said = texts(got, p)
    last = [x.split()[-1] if x.isupper() and x[-1].isalpha() else x for x in (a, b)]
    assert said and not any(x in said for x in last)
    assert any(all(x in what for x in last) for what in asked(got, p))
    assert readers.rounds <= 4 and not readers.leaks


@pytest.mark.parametrize(
    ("mark", "read_as", "p", "gone"),
    [
        ("4-who", "Owen Trask", 4, "PIKE"),
        ("4-who", "open: PIKE or TRASK", 4, "PIKE"),
        ("4-phone", "PHONE 2", 4, "PHONE 1"),
        ("8-number", "312-555-0145", 8, "0177"),
        ("8a", "April 4, 2025", 8, "April 3"),
    ],
)
def test_what_two_readers_read_differently_no_claim_says_and_the_examiner_is_asked(
    mark, read_as, p, gone
):
    _, got = run(facts={mark: read_as})
    assert texts(got, p) and gone not in texts(got, p)
    assert any("do not agree" in what for what in asked(got, p))


def test_a_mark_the_second_reader_passed_over_is_read_by_the_third():
    readers, got = run(facts={"4-who": None})
    assert len(got.claims) == len(RIGHT) and readers.rounds == 3 and not got.ask


def test_a_fact_only_one_reader_ever_read_holds_its_claim_back():
    never = {"4-who": None}
    _, got = run(facts=never, check=never, later=never)
    assert not texts(got, 4) and any("only one reader" in what for what in asked(got, 4))


def test_readers_who_pass_a_fault_all_the_same_do_not_get_it_kept():
    _, got = run(write={GAVE: GAVE.replace("DARNELL PIKE", "OWEN TRASK")}, stubborn=True)
    assert not texts(got, 4) and any("cannot stay" in what for what in asked(got, 4))


def test_a_later_reader_cannot_settle_a_dispute_by_taking_a_side():
    _, got = run(write={GAVE: GAVE.replace("DARNELL PIKE", "OWEN TRASK")}, naughty=GAVE)
    assert not re.search("PIKE|TRASK", texts(got, 4)) and asked(got, 4)


def test_without_a_checking_answer_that_can_be_read_nothing_borrowed_is_kept():
    names = [f"{r}-{k}-1{a}" for r in "2345" for k in ("facts", "check") for a in ("", "-again")]
    _, got = run(broken=names)
    assert got.claims and not any(c["borrowed"] for c in got.claims) and got.ask


def test_a_first_reading_that_cannot_be_read_leaves_every_paragraph_to_the_examiner():
    _, got = run(broken=["1-write-1", "1-write-1-again"])
    assert not got.claims and {x["paragraph"] for x in got.ask} == set(range(1, 12))
    assert all(x["what"].startswith("unread: ") for x in got.ask)


def test_a_claim_another_reader_adds_is_checked_like_the_others():
    text = "312-555-0177 called PHONE 1 at 9:40 p.m. on April 3, 2025."
    add = {"s": [1], "type": "timing", "text": text, "from": cites(RIGHT[8][4])}
    readers, got = run(gaps=lambda _: [{"p": "P8", "add": [add]}])
    assert text in texts(got, 8) and readers.rounds <= 4
    assert all(b["agreed"] for c in got.claims for b in c["borrowed"])


def test_a_claim_nobody_can_place_alone_carries_a_mark():
    vague = "Taken together, the messages show Det. Sole that PIKE took his orders from “Bishop.”"
    _, got = run(
        write={claim("Taken together"): vague}, flag=("the messages show", "which messages")
    )
    of = next(c for c in got.claims if c["paragraph"] == 9)
    assert any("which messages" in m for m in of["marks"]) and asked(got, 9)


@pytest.mark.parametrize(
    ("kind", "text", "span", "borrowed", "moved"),
    [
        ("communication", "Rusk paid Mabry $900 by Zelle on May 2.", "He paid $900", [], True),
        ("timing", "At 9:02 p.m. PIKE called TRASK.", "At 9:02 p.m. PIKE called TRASK.", [], False),
        (
            "communication",
            "At 9:02 p.m. PIKE called TRASK.",
            "At 9:02 p.m. he called TRASK.",
            ["PIKE"],
            True,
        ),
        (
            "communication",
            "He texted “I paid you” to 555-0101.",
            "He texted “I paid you”",
            [],
            False,
        ),
        ("event", "Rusk paid Mabry $900 by Zelle.", "He paid $900", [], False),
    ],
)
def test_what_rests_on_the_documents_word_never_keeps_a_type_code_alone_settles(
    kind, text, span, borrowed, moved
):
    of = [{"gives": "person", "fact": f} for f in borrowed]
    got = rests_elsewhere({"type": kind, "text": text, "span": span, "borrowed": of})
    assert bool(got) is moved


def row(n: int, text: str, page: int, label: str | None = None) -> GovDocParagraph:
    return GovDocParagraph(
        id=f"p:{n}", govdoc_id="g", para_no=n, label=label, page=page,
        char_start=0, char_end=len(text), text=text,
    )  # fmt: skip


LONG = "On March 4, 2025, the officer who had the phone in hand found that it had sent"


def test_a_sentence_cut_by_a_page_is_one_entry_and_its_words_are_found_over_the_cut():
    a, note, b = (
        row(1, LONG, 1),
        row(2, "2 See Exhibit 4.", 1),
        row(3, "three texts to 555-0101.", 2),
    )
    got = joined([a, note, b], {"p:1": CutEnds(ends=True), "p:3": CutEnds(opens=True)})
    assert [[r.id for r in w.rows] for w in got] == [["p:1", "p:3"], ["p:2"]]
    assert [(r.id, r.text[s:e]) for r, s, e in got[0].places("it had sent three texts")] == [
        ("p:1", "it had sent"),
        ("p:3", "three texts"),
    ]


@pytest.mark.parametrize(
    ("first", "second", "label"),
    [(LONG, "Three texts to 555-0101.", "7"), ("TABLE OF CALLS", "from the phone.", None)],
)
def test_a_numbered_paragraph_or_one_after_a_heading_is_not_joined(first, second, label):
    rows = [row(1, first, 1), row(2, second, 2, label)]
    got = joined(rows, {"p:1": CutEnds(ends=True), "p:2": CutEnds(opens=True)})
    assert len(got) == 2


def test_a_table_that_ends_on_a_small_word_does_not_take_in_the_next_paragraph() -> None:
    """The third locked test: the last row ended "tarp is on", so the reader was shown it and the
    correction after it as one, and filed the claim of each under the other."""
    text = (
        "Date  Time  From  To  Text\n10/14  0052  Marsh  Pruitt  go slow thru brill\n"
        "10/14  0131  Pruitt  Marsh  parked it. tarp is on"
    )
    cuts = {"p:1": CutEnds(ends=True), "p:2": CutEnds(opens=True)}
    after = row(2, "In my first report I put that Marsh sent the text. That is wrong.", 1)
    assert len(joined([row(1, text, 1), after], cuts)) == 2
    assert len(joined([row(1, text, 1), row(2, "the trailer like you said", 2)], cuts)) == 1

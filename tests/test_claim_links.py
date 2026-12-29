"""What a paragraph points back to (core/claims/links.py): what code keeps of the model's answer,
and what a claim may take from the sentence."""

from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from core.audit._llm_json import load_prompt
from core.claims import days, extract, links, places
from core.claims.extract import LocalClaimExtractor
from core.claims.left_out import why_alone
from core.claims.links import LinkFinder
from core.claims.places import Place
from core.contracts import ClaimType
from core.db import connect
from tests.fake_model import FakeModel
from tests.test_claim_days import _finder as _days
from tests.test_claim_places_sent import WITH_PLACE, _case
from tests.test_claim_pointers import _at, _doc
from tests.test_cloud import FakeCloud

PROMPT = "Links.\n{document}\nJSON only."
NUMBER = "VOSS lost a key on May 2, 2026. His number is (555) 555-0186."
SENT = 'At 9:15 p.m., VANN texted ROSS on Telegram "got the tickts".'
OWN = 'I believe "tickts" means pills. VOSS\'s number called ROSS at 7:48 p.m.'


def _link(words: str, source: int, sentence: str, what: str = "name", paragraph: int = 3):
    return {
        "paragraph": paragraph,
        "words": words,
        "what": what,
        "from": source,
        "sentence": sentence,
    }


def _found(rows: list[str], *answers: dict[str, object]) -> tuple[tuple[Place, ...], list[str]]:
    doc = _doc([(str(i), r) for i, r in enumerate(rows, 1)])
    finder = LinkFinder(FakeModel({"links": list(answers)}), PROMPT)
    return finder.places(doc[-1], doc), [d.reason for d in finder.drops]


TICKTS = _link("tickts", 2, 'VANN texted ROSS on Telegram "got the tickts"', "record")
VOSS = _link("VOSS's number", 1, "His number is (555) 555-0186.")


def test_each_link_brings_its_whole_sentence():
    got, dropped = _found([NUMBER, SENT, OWN], TICKTS, VOSS)
    assert dropped == []
    assert [(p.kind, p.paragraph_id, p.said, p.words) for p in got] == [
        ("record", _at(2), "tickts", SENT),
        ("name", _at(1), "VOSS's number", "His number is (555) 555-0186."),
    ]
    assert places.shown(got).startswith(f'"tickts": {SENT}\n"VOSS\'s number": His number')


@pytest.mark.parametrize(
    ("answers", "why"),
    [
        ([_link("VOSS's number", 0, "", "more_than_one")], "more than one earlier sentence"),
        ([VOSS, _link("VOSS's  number", 2, SENT)], "more than one earlier sentence"),
        ([_link("VOSS's phone", 1, "His number is (555) 555-0186.")], "words not verbatim"),
        ([_link("VOSS's number", 1, "His number is (555) 555-0187.")], "sentence not verbatim"),
        ([_link("VOSS's number", 1, "")], "sentence not verbatim"),
        ([_link("VOSS's number", 3, "I believe")], "not an earlier paragraph"),
        ([_link("VOSS's number", 4, "I believe")], "not an earlier paragraph"),
    ],
)
def test_an_answer_code_cannot_confirm_gives_no_link(answers, why):
    got, dropped = _found([NUMBER, SENT, OWN], *answers)
    assert got == ()
    assert len(dropped) == 1 and why in dropped[0]


def test_words_that_mean_several_things_get_a_sentence_for_each():
    own = "Both numbers called ROSS. That number called VANN."
    second = "ROSS uses (555) 555-0111."
    answers = [_link(w, n, s) for w in ("Both numbers", "That number")
               for n, s in ((1, "His number is (555) 555-0186."), (2, second))]  # fmt: skip
    got, dropped = _found([NUMBER, second, own], *answers, answers[0])
    assert [p.paragraph_id for p in got] == [_at(1), _at(2)]
    assert dropped == ["more than one earlier sentence could be meant"]


def test_a_table_gives_the_line_that_is_meant_with_the_column_names():
    rows = [
        "Date  Time  Message",
        'Jan. 22  9:15 p.m.  "got the tickts"',
        'Jan. 23  9:18 p.m.  "ok"',
    ]
    doc = _doc([(None, "\n".join(rows)), ("2", OWN)])
    link = _link("tickts", 1, 'Jan. 22 9:15 p.m. "got the tickts"', "record", 2)
    got = LinkFinder(FakeModel({"links": [link]}), PROMPT).places(doc[1], doc)
    assert [p.words for p in got] == ["\n".join(rows[:2])]


def test_a_belief_explains_no_name():
    said = "Based on the bills, I believe (555) 555-0186 is VOSS's number."
    got, dropped = _found([said, SENT, OWN], _link("VOSS's number", 1, said))
    assert got == () and dropped == ["the sentence is a belief"]
    own = "They used the plan described in paragraph 1."
    answers = [_link("the plan described in paragraph 1", 1, s) for s in ("One came.", "Two came.")]
    assert len(_found(["One came. Two came.", SENT, own], *answers)[0]) == 2


def test_a_link_brings_three_sentences_at_most_and_a_paragraph_eight_links():
    long = "One came. Two came. Three came. Four came."
    assert _found([long, SENT, OWN], _link("tickts", 1, long))[1] == [
        "more than one sentence's worth"
    ]
    own = "He used " + ", ".join(f"the {w}" for w in "ab cd ef gh ij kl mn op qr".split()) + "."
    many = [_link(f"the {w}", 1, "One came.") for w in "ab cd ef gh ij kl mn op qr".split()]
    got, dropped = _found([long, SENT, own], *many)
    assert len(got) == 8 and dropped == ["more than 8 for one paragraph"]


@pytest.mark.parametrize(
    ("source", "words"),
    [
        (f"On May 4, 2026, they met. {SENT}", f"On May 4, 2026, they met.\n{SENT}"),
        (f"{SENT} On May 4, 2026, they met.", SENT),  # a later sentence's day is not its day
        (f"On May 4, 2026, they met. The next day they spoke. {SENT}", SENT),
        (f"On May 4 and May 6, 2026, they met. {SENT}", SENT),
        (f"Between May 4 and May 9, 2026, they met. {SENT}", SENT),
        (f"On the night of May 4, 2026, they met. {SENT.replace('9:15 p.m.', '1:15 a.m.')}",
         SENT.replace("9:15 p.m.", "1:15 a.m.")),
    ],
)  # fmt: skip
def test_a_record_told_of_without_its_day_brings_its_paragraphs_one_day(source, words):
    got, _ = _found([NUMBER, source, OWN], TICKTS)
    assert [p.words for p in got] == [words]


def _claims(
    *texts: str, rows=(NUMBER, f"On May 4, 2026, they met. {SENT}", OWN), links_=(TICKTS, VOSS)
):
    doc = _doc([(str(i), r) for i, r in enumerate(rows, 1)])
    claims = [{"text": t, "claim_type": "content_meaning", "span": "I believe"} for t in texts]
    model = FakeModel({"claims": claims})
    ex = LocalClaimExtractor(model, template=WITH_PLACE)
    ex.link_finder = LinkFinder(FakeModel({"links": list(links_)}), PROMPT)
    return [c.text for c in ex.extract_paragraph(doc[-1], doc)], [d.reason for d in ex.drops], ex


def test_a_claim_may_take_what_the_sentence_says_and_its_date_only_for_that_record():
    good = [
        'The affiant believes "tickts" in the Telegram message "got the tickts" that VANN sent ROSS'
        " at 9:15 p.m. on May 4, 2026 means pills.",
        "VOSS's number, (555) 555-0186, called ROSS at 7:48 p.m.",
    ]
    bad = [
        "VOSS's number, (555) 555-0186, called ROSS at 7:48 p.m. on May 4, 2026.",  # the message's
        "VOSS's number, (555) 555-0186, called ROSS at 7:48 p.m. on May 2, 2026.",  # not sent
        "VOSS's number, (555) 555-0187, called ROSS at 7:48 p.m.",
        "VOSS's number called ROSS on Signal at 7:48 p.m.",
        'The affiant believes "got the tickts now" means pills.',
    ]
    kept, dropped, _ = _claims(*good, *bad)
    assert kept == good
    assert len(dropped) == len(bad), dropped


def test_a_claim_takes_the_date_of_a_record_it_tells_of_in_other_words():
    def stray(said: str, claim: str) -> list[str]:
        words = "On April 8, 2026 I found a net in the brook."
        p = places.Place("record", "p1", "paragraph 5", ((0, len(words)),), words, said=said)
        return places.stray_days(claim, "It is stamped 0612 hrs.", [p])

    told = "the morning after I watched the net"
    assert not stray(
        told, "It is stamped the morning after the affiant watched the net on April 8, 2026."
    )
    assert stray(told, "The affiant watched the camera on April 8, 2026.")
    cited = "the volume of contact described in paragraph 7"
    assert not stray(
        cited, "Based on the volume of contact on April 8, 2026, the affiant believes it."
    )
    assert stray("those messages", "Two messages were sent on April 8, 2026.")  # says nothing


def test_a_names_sentence_never_lends_its_date():
    source = "On May 2, 2026, VOSS, who uses (555) 555-0186, lost a key."
    text = "VOSS's number, (555) 555-0186, called ROSS at 7:48 p.m. on May 2, 2026."
    link = _link("VOSS's number", 1, source)
    kept, dropped, _ = _claims(text, rows=(source, SENT, OWN), links_=[link])
    assert kept == [] and dropped == ["numbers not in paragraph: ['May 2, 2026']"]


def test_a_record_takes_the_day_its_own_paragraph_got_from_an_earlier_one():
    rows = ("On May 4, 2026, they met.", f"While they met, {SENT}", OWN)
    doc = _doc([(str(i), r) for i, r in enumerate(rows, 1)])
    ex = LocalClaimExtractor(FakeModel({"claims": []}), template=WITH_PLACE)
    ex.link_finder = LinkFinder(FakeModel({"links": [TICKTS]}), PROMPT)
    ex.extract_paragraph(doc[2], doc)
    assert len(ex.places[doc[2].id]) == 1  # each job runs without the other
    day = {"paragraph": 2, "from": 1, "date": "May 4, 2026", "tie": "While they met"}
    ex.day_finder = _days(day)
    ex.extract_paragraph(doc[2], doc)
    assert [(p.kind, p.said, p.words) for p in ex.places[doc[2].id]] == [
        ("record", "tickts", rows[1]),
        ("record", "tickts", rows[0]),
    ]
    assert places.shown(ex.places[doc[2].id]) == (
        f'"tickts": {rows[1]}\nThe day of "tickts": {rows[0]}'
    )
    twice = [replace(p, said='"the text"') for p in ex.places[doc[2].id]]
    assert places.shown([*ex.places[doc[2].id], *twice]).startswith('"tickts", "the text": While')


def test_the_case_keeps_each_link_and_the_claim_waits(tmp_path, monkeypatch):
    text = 'ROSS called VANN, who sent "running late, 9 bags", at 3:40 p.m.'
    link = _link("VANN", 1, 'VANN texted ROSS "running late, 9 bags"', "record", 2)
    unsure = _link("ROSS", 0, "", "more_than_one", 2)
    build = LocalClaimExtractor.__init__

    def with_links(self, *a, **k):
        build(self, *a, **k)
        self.link_finder = LinkFinder(
            FakeModel({"links": [link, unsure]}, run_id="run:fake:links"), PROMPT
        )

    monkeypatch.setattr(LocalClaimExtractor, "__init__", with_links)
    conn = _case(
        tmp_path, {"text": text, "claim_type": "communication", "span": "ROSS called VANN"}
    )
    entry = [
        json.loads(r[0])
        for r in conn.execute("SELECT payload_json FROM audit_log WHERE action = 'claims.proposed'")
    ]
    assert [(p["kind"], p.get("said")) for e in entry for p in e.get("places", ())][:2] == [
        ("date", None),
        ("record", "VANN"),
    ]
    refused = [d["reason"] for e in entry for d in e["links_not_kept"]]
    assert refused == ["more than one earlier sentence could be meant"]
    assert {e["link_rules_version"] for e in entry} == {links.LINK_RULES_VERSION}
    assert conn.execute(
        "SELECT COUNT(*) FROM model_calls WHERE model_run_id = 'run:fake:links'"
    ).fetchone() == (1,)
    why = why_alone(conn, "para:gd1:2", text, ClaimType.COMMUNICATION)
    assert [(p.name, p.said) for p in why.places] == [("paragraph 1", "VANN")]


def test_a_failed_call_leaves_the_document_without_links(tmp_path):
    doc = _doc([("1", SENT), ("2", OWN)])
    finder = LinkFinder(FakeModel({"links": [{"paragraph": 2}]}), PROMPT)
    assert finder.places(doc[1], doc) == () and finder.places(doc[0], doc) == ()
    assert finder.failed == {"gd1"} and len(finder.model.prompts) == 1


def test_the_app_never_runs_the_links(tmp_path, monkeypatch):
    """Off since 1 of 267 links was wrong on the last unseen test; only the eval may run them. Even
    with every prompt there and a cloud model, the product's extractor has none, and no days."""
    assert links.create(None, PROMPT) is None  # type: ignore[arg-type] - no cloud: never opened
    for name, text in {
        "claims.md": "{paragraph} {place}",
        "claim_days.md": "{document}",
        "claim_links.md": "{document}",
    }.items():
        (tmp_path / name).write_text(f"<!-- prompt starts -->\n{text}", encoding="utf-8")
    signed = lambda name, d=tmp_path: load_prompt(name, d)  # noqa: E731
    monkeypatch.setattr(extract, "load_prompt", signed)
    monkeypatch.setattr(days, "PROMPTS_DIR", tmp_path)
    conn = connect(tmp_path / "case.db")
    made = extract.create(conn, cloud_model=FakeCloud([]))
    assert made.day_finder is None and made.link_finder is None
    root = Path(extract.__file__).parents[2]
    users = sorted(
        p.relative_to(root).as_posix()
        for top in ("core", "ui", "cli")
        for p in (root / top).rglob("*.py")
        if re.search(r"claims import .*\blinks\b|claims\.links\b", p.read_text(encoding="utf-8"))
    )
    assert users == ["core/claims/extract.py", "core/claims/propose.py"]  # a type, a version

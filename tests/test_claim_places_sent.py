"""Claim proposal with the one earlier place beside the paragraph: what is sent, what a claim may
take from it, and what the case keeps (core/claims/extract.py, propose.py, left_out.py)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from core.audit._llm_json import load_prompt
from core.claims import places
from core.claims.days import DayFinder
from core.claims.extract import LocalClaimExtractor
from core.claims.left_out import why_alone
from core.claims.propose import PROPOSE_ACTION, load_paragraphs, propose_claims
from core.contracts import ClaimType, GovDocParagraph
from core.db import apply_schema, connect
from tests.fake_model import FakeModel
from tests.test_claim_pointers import _doc

NOW = datetime(2026, 12, 24, tzinfo=UTC)
WITH_PLACE = "Split it.\nParagraph:\n{paragraph}\nEarlier place:\n{place}\nJSON only."

DATED = 'On May 4, 2026 at 3:10 p.m., VANN texted ROSS "running late, 9 bags".'
UNDATED = 'At 3:40 p.m., ROSS called VANN. ROSS then texted "come over".'
ROWS = (
    "Row  Date  Time  From  To\n1  05/04/2026  9:00 a.m.  VANN  ROSS\n2  05/04/2026  9:30 a.m."
    "  ROSS  VANN"
)
CITING = "The call in row 2 of Table 2 was not answered."
DOC = [("1", DATED), ("2", UNDATED), (None, "Table 2. Calls"), (None, ROWS), ("3", CITING)]


def _claim(text: str, span: str, kind: str = "communication") -> dict[str, object]:
    return {"text": text, "claim_type": kind, "span": span}


def _days(date: str = "May 4, 2026", tie: str = "At 3:40 p.m.") -> DayFinder:
    """A day job whose model says paragraph 2 is on the date paragraph 1 writes."""
    day = {"paragraph": 2, "from": 1, "date": date, "tie": tie}
    return DayFinder(FakeModel({"days": [day]}, run_id="run:fake:days"), "Days: {document}")


def _extract(n: int, *claims: dict[str, object], template: str = WITH_PLACE):
    """What the extractor makes of the model's claims for paragraph n, its prompt and its drops."""
    model = FakeModel({"claims": list(claims)})
    ex = LocalClaimExtractor(model, template=template)
    ex.day_finder = _days()
    doc: list[GovDocParagraph] = _doc(DOC)
    got = [c.text for c in ex.extract_paragraph(doc[n - 1], doc)]
    return got, model.prompts[0], [d.reason for d in ex.drops]


CALL = "At 3:40 p.m. on May 4, 2026, ROSS called VANN."


def test_a_prompt_without_the_slot_is_sent_no_place():
    got, prompt, drops = _extract(2, _claim(CALL, "ROSS called VANN"), template="P: {paragraph}")
    assert prompt == f"P: {UNDATED}" and got == []
    assert drops == ["numbers not in paragraph: ['2026', '4']"]
    assert "{place}" in load_prompt("claims.md")  # signed v1.2


def test_only_the_place_is_sent_beside_the_paragraph():
    _, prompt, _ = _extract(2)
    assert prompt == WITH_PLACE.replace("{paragraph}", UNDATED).replace(
        "{place}", f"The day: {DATED}"
    )
    _, prompt, _ = _extract(5)
    assert (
        f"Earlier place:\nTable 2: {ROWS.replace(chr(10) + ROWS.splitlines()[1], '')}\nJSON"
        in prompt
    )
    _, prompt, _ = _extract(1)
    assert "Earlier place:\nnone\nJSON" in prompt


def test_a_claim_may_take_the_date_but_not_the_words_of_a_dated_sentence():
    got, _, drops = _extract(
        2,
        _claim(CALL, "ROSS called VANN"),
        _claim('On May 4, 2026, VANN texted ROSS "running late, 9 bags".', "ROSS called VANN"),
        _claim("At 3:40 p.m. on May 5, 2026, ROSS called VANN.", "ROSS called VANN"),
        _claim('ROSS texted "come over running late".', 'ROSS then texted "come over"'),
    )
    assert got == [CALL]
    assert [d.split(":")[0] for d in drops] == [
        "quote not verbatim in paragraph",
        "numbers not in paragraph",
        "quote not verbatim in paragraph",
    ]


def test_a_message_the_paragraph_names_by_its_time_may_be_quoted_from_the_dated_sentence():
    own = 'In the 3:10 p.m. message "bags" means drugs. He called at 3:40 p.m.'
    said = 'In the message VANN sent at 3:10 p.m. on May 4, 2026, "running late, 9 bags", bags are'
    for text, kept in (
        (own, True),
        (own.replace("the 3:10 p.m. message", "another message"), False),
    ):
        doc = _doc([("1", DATED), ("2", text)])
        claim = _claim(f"{said} drugs.", '"bags" means drugs', "content_meaning")
        ex = LocalClaimExtractor(FakeModel({"claims": [claim]}), template=WITH_PLACE)
        ex.day_finder = _days(tie="He called")
        assert len(ex.extract_paragraph(doc[1], doc)) == kept
        assert [d.reason for d in ex.drops] == ["quote not verbatim in paragraph"] * (not kept)


def test_the_place_gives_one_day_only():
    doc = _doc(
        [
            (
                "1",
                "The phone was at the ramp from 20:31 to 20:44 on May 4, 2026 (UTC May 5, 2026).",
            ),
            ("2", "They met between 20:31 and 20:44."),
        ]
    )
    texts = [f"They met between 20:31 and 20:44 on May {d}, 2026." for d in (4, 5)]
    model = FakeModel({"claims": [_claim(t, "They met", "event") for t in texts]})
    ex = LocalClaimExtractor(model, template=WITH_PLACE)
    ex.day_finder = _days(tie="They met")
    assert ex.extract_paragraph(doc[1], doc) == []  # it writes two days: neither is certain
    day = places.Place("date", "p", "paragraph 1", ((0, 1),), doc[0].text, "May 4, 2026")
    assert [places.stray_days(t, doc[1].text, [day]) for t in texts] == [[], ["May 5, 2026"]]


def test_a_cited_row_may_be_quoted():
    row = "2 05/04/2026 9:30 a.m. ROSS VANN"
    text = f'The call in row 2 of Table 2, "{row}", was not answered.'
    assert _extract(5, _claim(text, "was not answered"))[0] == [text]


def _case(tmp_path, *answers: dict[str, object], template: str = WITH_PLACE):
    """A stored case proposed with the answers for paragraph 2, and none for the others."""
    conn = connect(tmp_path / "case.db")
    apply_schema(conn)
    conn.execute("PRAGMA foreign_keys = OFF")  # paragraphs without a full govdoc row
    for p in _doc(DOC):
        conn.execute(
            "INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label, char_start,"
            " char_end, text, ocr) VALUES (?, ?, 1, ?, ?, 0, ?, ?, 0)",
            (p.id, p.govdoc_id, p.para_no, p.label, p.char_end, p.text),
        )
    conn.commit()
    model = FakeModel(
        lambda prompt: json.dumps({"claims": list(answers) if f":\n{UNDATED}" in prompt else []})
    )
    ex = LocalClaimExtractor(model, template=template)
    if template == WITH_PLACE:  # extract.create gives none to a prompt that has no slot
        ex.day_finder = _days()
    for p in load_paragraphs(conn):  # one at a time, as the app does
        propose_claims(conn, ex, [p], lambda: NOW)
    return conn


def _logged(conn) -> list[dict[str, object]]:
    rows = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (PROPOSE_ACTION,)
    )
    return [json.loads(r[0]) for r in rows]


def test_the_case_keeps_which_place_was_sent_and_the_claim_waits(tmp_path):
    conn = _case(tmp_path, _claim(CALL, "ROSS called VANN"))
    sent = [p for e in _logged(conn) for p in e.get("places", ())]
    assert [(p["paragraph_id"], p["from"], p["kind"]) for p in sent] == [
        ("para:gd1:2", "para:gd1:1", "date"),
        ("para:gd1:5", "para:gd1:4", "row"),
    ]
    why = why_alone(conn, "para:gd1:2", CALL, ClaimType.COMMUNICATION)
    assert why and len(why.places) == 1
    assert (why.places[0].name, why.places[0].words) == ("paragraph 1", DATED)
    assert why.names == ()  # the date is not called unwritten: the line names where it stands


@pytest.mark.parametrize("text", ['ROSS texted VANN "come over".', "ROSS called VANN at 3:40 p.m."])
def test_a_claim_that_takes_nothing_from_the_place_says_nothing_of_it(tmp_path, text):
    conn = _case(tmp_path, _claim(text, "ROSS called VANN"))
    assert why_alone(conn, "para:gd1:2", text, ClaimType.COMMUNICATION).places == ()


def test_with_the_signed_prompt_the_log_entry_is_what_it_was(tmp_path):
    conn = _case(tmp_path, template="P:\n{paragraph}")
    assert all("places" not in e for e in _logged(conn))


def test_the_case_keeps_the_call_that_named_the_day_and_what_code_refused(tmp_path, monkeypatch):
    conn = _case(tmp_path, _claim(CALL, "ROSS called VANN"))
    kept = conn.execute(
        "SELECT subject_json, prompt, outcome FROM model_calls WHERE model_run_id = 'run:fake:days'"
    ).fetchall()
    assert len(kept) == 1 and kept[0][0] == '["gd1"]' and UNDATED in kept[0][1]
    assert {tuple(e["days_not_kept"]) for e in _logged(conn)} == {()}
    monkeypatch.setitem(globals(), "_days", lambda: DayFinder(FakeModel("no"), "Days: {document}"))
    (tmp_path / "2").mkdir()
    conn = _case(tmp_path / "2", _claim(CALL, "ROSS called VANN"))
    refused = [d for e in _logged(conn) for d in e["days_not_kept"]]
    assert len(refused) == 1 and refused[0]["paragraph_id"] is None
    assert [p["kind"] for e in _logged(conn) for p in e.get("places", ())] == ["row"]

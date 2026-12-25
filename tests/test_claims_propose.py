"""`baker claims propose`: proposals stored with their model run, never accepted by the tool."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from cli.main import main as cli_main
from core.audit._local_model import MODEL_CONFIG_ENV
from core.casework import jobs
from core.claims import extract
from core.claims.propose import (
    PROPOSE_ACTION,
    ProposeResult,
    load_paragraphs,
    propose_claims,
    without_cut_sentences,
)
from core.contracts import ClaimStatus, ClaimType, GovDocParagraph
from core.db import apply_schema, connect
from core.ingest.govdoc import CutEnds
from core.llm.runtime import FakeModel
from core.review import actions, audit_log

NOW = datetime(2026, 10, 8, tzinfo=UTC)
P1 = 'On March 12, 2026, PETROV wrote to @northstar: "need 2 more by friday".'
P2 = "I believe there is probable cause."


def _db(tmp_path):
    conn = connect(tmp_path / "case.db")
    apply_schema(conn)
    conn.execute("PRAGMA foreign_keys = OFF")  # paragraphs without a full govdoc row
    for i, text in enumerate((P1, P2), start=1):
        conn.execute(
            "INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label, char_start,"
            " char_end, text, ocr) VALUES (?, 'gd1', 1, ?, ?, 0, ?, ?, 0)",
            (f"para:gd1:{i}", i, str(i), len(text), text),
        )
    conn.commit()
    return conn


def respond(prompt: str) -> str:
    if "need 2 more" in prompt:
        return json.dumps(
            {
                "claims": [
                    {
                        "text": 'On March 12, 2026, PETROV wrote "need 2 more by friday".',
                        "claim_type": "communication",
                        "span": "PETROV wrote to @northstar",
                    },
                    {  # a number the paragraph never says: dropped
                        "text": "PETROV wrote 3 messages.",
                        "claim_type": "count",
                        "span": "PETROV wrote",
                    },
                ]
            }
        )
    return json.dumps({"claims": []})


def test_proposals_are_stored_as_proposed_with_their_run(tmp_path):
    conn = _db(tmp_path)
    model = FakeModel(name="fake-14b", respond=respond)
    ex = extract.create(conn, model=model)
    r = propose_claims(conn, ex, load_paragraphs(conn), clock=lambda: NOW)

    assert [c.text for c in r.claims] == [
        'On March 12, 2026, PETROV wrote "need 2 more by friday".'
    ]
    assert len(r.drops) == 1 and "numbers not in paragraph" in r.drops[0].reason
    row = conn.execute("SELECT status, model_run_id FROM claims").fetchone()
    assert row == (ClaimStatus.PROPOSED.value, r.model_run_id)
    run = conn.execute("SELECT purpose, model_name FROM model_runs").fetchone()
    assert run == ("claims", "fake-14b")
    assert conn.execute("SELECT COUNT(*) FROM model_calls").fetchone()[0] == 2  # both paragraphs
    (payload,) = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ?", (PROPOSE_ACTION,)
    ).fetchone()
    assert json.loads(payload)["claims"] == [c.id for c in r.claims]
    assert audit_log.verify_chain(conn)


def test_paragraphs_with_claims_are_skipped(tmp_path):
    conn = _db(tmp_path)
    actions.add_claim(
        conn,
        "C01",
        "para:gd1:1",
        "PETROV wrote to @northstar.",
        ClaimType.COMMUNICATION,
        "expert:test",
    )
    model = FakeModel(respond=respond)
    r = propose_claims(conn, extract.create(conn, model=model), load_paragraphs(conn))
    assert r.skipped == ["para:gd1:1"] and r.claims == []
    assert len(model.calls) == 1  # only the paragraph without claims

    # Proposing again changes nothing: every paragraph with a proposal is skipped too.
    again = propose_claims(conn, extract.create(conn, model=model), load_paragraphs(conn))
    assert again.claims == [] and len(model.calls) == 1


def test_unknown_paragraph_is_refused(tmp_path):
    conn = _db(tmp_path)
    with pytest.raises(ValueError, match="no such paragraph"):
        load_paragraphs(conn, ["para:gd1:9"])
    assert [p.id for p in load_paragraphs(conn, ["para:gd1:2"])] == ["para:gd1:2"]


HALVES = (
    "1. The phone holds 212 messages. I reviewed each of them with Det. Ruiz.\nNotably, none of",
    "the 212 messages was sent at 11:35 p.m. by Mr. Diaz. The unit found two calls.",
    "None of the calls was answered by",
    "2. Two calls were placed.",
)


def _halves(tmp_path):
    """A sentence cut in two by a layout the reader misread, as in the re-test of 2026-12-24."""
    conn = _db(tmp_path)
    conn.execute("DELETE FROM govdoc_paragraphs")
    for i, text in enumerate(HALVES, start=1):
        conn.execute(
            "INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label, char_start,"
            " char_end, text, ocr) VALUES (?, 'gd1', 1, ?, ?, 0, ?, ?, 0)",
            (f"para:gd1:{i}", i, text[0] if text[0].isdigit() else None, len(text), text),
        )
    conn.commit()
    return conn


def test_half_a_sentence_never_goes_to_the_model(tmp_path):
    conn = _halves(tmp_path)
    model = FakeModel(respond=lambda _: json.dumps({"claims": []}))
    r = propose_claims(conn, extract.create(conn, model=model), load_paragraphs(conn))
    sent = [c.split("Paragraph:\n", 1)[1].split("\n\nEarlier sentences")[0] for c in model.calls]
    assert sent == [
        "1. The phone holds 212 messages. I reviewed each of them with Det. Ruiz.",
        "The unit found two calls.",
        "2. Two calls were placed.",
    ]
    text = {p.id: p.text for p in load_paragraphs(conn)}  # whole, for the screens
    cut = [text[c.paragraph_id][c.start : c.end] for c in r.cut]
    assert cut == [
        "Notably, none of",
        "the 212 messages was sent at 11:35 p.m. by Mr. Diaz.",
        "None of the calls was answered by",
    ]
    (payload,) = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ?", (PROPOSE_ACTION,)
    ).fetchone()
    assert [
        text[c["paragraph_id"]][c["start"] : c["end"]] for c in json.loads(payload)["cut_sentences"]
    ] == cut
    assert audit_log.verify_chain(conn)


def _paragraph(text: str) -> GovDocParagraph:
    where = {"page": 1, "para_no": 1, "label": None, "char_start": 0, "char_end": len(text)}
    return GovDocParagraph(id="p", govdoc_id="g", text=text, **where)


@pytest.mark.parametrize(
    "half",
    [
        "DOE admitted sending the messages listed in Ex. B only after",
        "He sent the photographs attached as Exh. 4 only when",
        "None of the photographs in Fig. 3 was sent by",
        "DOE lived at 12 Oak Blvd. Apartment 3 was not",
        "Under Sec. IV of the order no",
        "The Dept. Homeland office did not",
        "The Dep't. Of Justice never",
        "DOE bought the pills from Roe et al. None of",
        "Annx. B does not list",
        'DOE wrote "Come now. Bring the money and',
        "DOE wrote “I am out. Do not",
    ],
)
def test_no_piece_of_a_cut_sentence_is_sent(half):
    """The stop after 'Ex.' ends no sentence: 'DOE admitted sending the messages listed in Ex.'
    went to the model, and only 'B only after' was held back."""
    p = _paragraph(f"5. The phone was seized. {half}")
    kept, cut = without_cut_sentences(p, CutEnds(ends=True))
    assert kept.text == "5. The phone was seized."
    assert [p.text[c.start : c.end] for c in cut] == [half]


def test_the_end_of_a_quotation_cut_at_its_start_is_held_back_whole():
    p = _paragraph('now. Bring it," and he left. The phone was off.')
    assert without_cut_sentences(p, CutEnds(opens=True))[0].text == "The phone was off."


@pytest.mark.parametrize(
    "whole",
    [
        "Det. Ruiz called DIAZ.",
        "He sent an SMS.",
        "I spoke with Diaz.",
        "DOE deleted the app.",
        'The screen is 6.1" wide.',
        'He wrote "ok" twice.',
    ],
)
def test_a_whole_sentence_before_the_cut_one_is_still_sent(whole):
    p = _paragraph(f"5. {whole} Nothing in the log")
    assert without_cut_sentences(p, CutEnds(ends=True))[0].text == f"5. {whole}"


def test_a_paragraph_with_no_cut_sentence_is_sent_as_stored(tmp_path):
    conn = _db(tmp_path)
    model = FakeModel(respond=respond)
    r = propose_claims(conn, extract.create(conn, model=model), load_paragraphs(conn))
    assert r.cut == []
    assert all(any(p in c for c in model.calls) for p in (P1, P2))


def test_cli_propose_without_a_model_config_says_so(tmp_path, monkeypatch, capsys):
    _db(tmp_path).close()
    monkeypatch.setenv(MODEL_CONFIG_ENV, str(tmp_path / "missing.json"))
    assert cli_main(["claims", "--db", str(tmp_path / "case.db"), "propose"]) == 2
    assert "no model config" in capsys.readouterr().err


@pytest.mark.parametrize("too_long", [True, False])
def test_cli_says_why_no_day_was_found(tmp_path, monkeypatch, capsys, too_long):
    """A document too long to send was never read for its days: the model did not fail to answer."""
    _db(tmp_path).close()
    got = ProposeResult(model_run_id=None, days_failed=True, days_too_long=too_long)
    monkeypatch.setattr("core.claims.propose.propose_claims", lambda *_a: got)
    monkeypatch.setattr(extract, "create", lambda *_a, **_k: None)
    assert cli_main(["claims", "--db", str(tmp_path / "case.db"), "propose"]) == 0
    err = capsys.readouterr().err
    assert (jobs.LONG_DAYS in err, jobs.NO_DAYS in err) == (too_long, not too_long)

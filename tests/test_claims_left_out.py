"""What a claim proposal left out, named on the Set up page (core/claims/left_out.py)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from core.claims import extract
from core.claims.left_out import (
    Alone,
    LeftOut,
    Retyped,
    left_out,
    retyped,
    unwritten_names,
    waits_alone,
    why_alone,
)
from core.claims.propose import load_paragraphs, propose_claims
from core.contracts import ClaimStatus, ClaimType
from core.llm.runtime import FakeModel
from core.review import actions, audit_log
from tests.test_claims_propose import _db

NOW = datetime(2026, 12, 24, tzinfo=UTC)

P3 = (
    'On March 12, 2026, PETROV wrote to @northstar: "need 2 more by friday". '
    "REYES called PETROV at 9:05 p.m. that night. "
    "Neither of them wrote again."
)


def _claim(text: str, span: str, kind: str = "communication") -> dict:
    return {"text": text, "claim_type": kind, "span": span}


def _case(tmp_path, *answers: object):
    """A case with paragraph 1 = P3 and paragraph 2 = 'I believe ...', and a model that gives
    `answers` in order."""
    conn = _db(tmp_path)
    conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:1'", (P3,))
    conn.commit()
    given = iter(answers)

    def respond(_prompt: str) -> str:
        a = next(given)
        return a if isinstance(a, str) else json.dumps({"claims": a})

    return conn, extract.create(conn, model=FakeModel(respond=respond), reuse=False)


QUOTE = 'On March 12, 2026, PETROV wrote to @northstar "need 2 more by friday".'
CALL = "REYES called PETROV at 9:05 p.m."


def test_nothing_is_listed_before_a_proposal(tmp_path):
    conn, _ = _case(tmp_path)
    got = left_out(conn)
    assert not got.dropped and not got.unclaimed and not got.unread


def test_a_sentence_no_claim_came_from_is_listed(tmp_path):
    conn, ex = _case(tmp_path, [_claim(QUOTE, "PETROV wrote to @northstar")], [])
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    got = left_out(conn)
    assert [(p.paragraph_id, p.sentences) for p in got.unclaimed] == [
        (
            "para:gd1:1",
            ("REYES called PETROV at 9:05 p.m. that night.", "Neither of them wrote again."),
        ),
        ("para:gd1:2", ("I believe there is probable cause.",)),
    ]
    assert not got.dropped and not got.unread


def test_a_dropped_proposal_names_its_paragraph_and_its_sentence_stays_listed(tmp_path):
    """The re-test lost true claims in silence: the app gave one total. A dropped proposal
    claims no sentence, so its sentence is on the list as well."""
    wrong = "REYES called PETROV at 9:07 p.m."
    conn, ex = _case(
        tmp_path,
        [
            _claim(wrong, "REYES called PETROV at 9:05 p.m."),
            _claim(QUOTE, "PETROV wrote to @northstar"),
            _claim(QUOTE, "PETROV wrote to @northstar"),  # a repeat loses nothing: not named
        ],
        "not json",
    )
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    got = left_out(conn)
    assert [(d.paragraph_id, d.why) for d in got.dropped] == [
        ("para:gd1:1", ("it gives a number the paragraph does not write",)),
        ("para:gd1:2", ("the model's whole answer could not be used",)),
    ]
    assert "REYES called PETROV at 9:05 p.m. that night." in got.unclaimed[0].sentences
    assert wrong not in str(got)  # never the model's unverified words


def test_a_quote_counts_the_sentence_it_was_read_from(tmp_path):
    conn, ex = _case(
        tmp_path, [_claim(QUOTE, "On March 12, 2026"), _claim(CALL, "REYES called PETROV")], []
    )
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    assert left_out(conn).unclaimed[0].sentences == ("Neither of them wrote again.",)


def test_a_short_span_that_stands_in_two_sentences_counts_only_the_nearer_one(tmp_path):
    """'PETROV' is in both sentences: only the sentence that shares the claim's words counts, so
    the other is not hidden."""
    conn, ex = _case(tmp_path, [_claim(CALL, "PETROV")], [])
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    first, last = left_out(conn).unclaimed[0].sentences
    assert first.startswith("On March 12") and last == "Neither of them wrote again."


def test_a_paragraph_never_read_is_named(tmp_path):
    """One the expert had already given a claim, and one a stopped run did not reach."""
    conn, ex = _case(tmp_path, [])
    actions.add_claim(
        conn, "C01", "para:gd1:2", "It is so.", ClaimType.EVENT, "expert:Test", lambda: NOW
    )
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    got = left_out(conn)
    assert [(u.paragraph_id, u.has_claim) for u in got.unread] == [("para:gd1:2", True)]


def test_only_the_latest_proposal_of_a_paragraph_counts(tmp_path):
    conn, ex = _case(tmp_path, "not json", [], [_claim(QUOTE, "PETROV wrote to @northstar")], [])
    paras = load_paragraphs(conn)
    propose_claims(conn, ex, paras, lambda: NOW)
    assert left_out(conn).dropped
    propose_claims(conn, ex, paras, lambda: NOW)
    got = left_out(conn)
    assert not got.dropped and len(got.unclaimed[0].sentences) == 2


def test_removing_a_claim_does_not_list_its_sentence(tmp_path):
    """The expert read that sentence's claim and removed it: it was not left out in silence."""
    conn, ex = _case(tmp_path, [_claim(QUOTE, "PETROV wrote to @northstar")], [])
    (c,) = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).claims
    before = left_out(conn)
    actions.set_claim_status(conn, c.id, ClaimStatus.REMOVED, "expert:Test")
    assert left_out(conn) == before


def test_unwritten_names_reads_the_whole_paragraph(tmp_path):
    conn, _ = _case(tmp_path)
    assert unwritten_names(conn, "para:gd1:1", "PETROV wrote on Signal.") == ["Signal"]
    assert unwritten_names(conn, "para:gd1:1", CALL) == []
    assert unwritten_names(conn, "para:none", CALL) == []


# ---------------------------------------------------------------- attack on the list, 2026-12-24


def _one(tmp_path, text: str, claims: list[dict]):
    conn, ex = _case(tmp_path, claims, [])
    conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:1'", (text,))
    conn.commit()
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    return conn, left_out(conn)


CALLS = (
    "The log shows 9 calls between PETROV and REYES in March, none of which lasted longer than"
    " five minutes, and PETROV then sent REYES a photograph."
)


def test_the_part_of_a_sentence_no_claim_says_is_listed(tmp_path):
    """One claim from a sentence hid the rest of it: the re-test lost "none of which lasted
    longer than five minutes" this way."""
    calls = _claim(
        "The log shows 9 calls between PETROV and REYES in March.", "The log shows 9 calls", "count"
    )
    photo = _claim("PETROV sent REYES a photograph.", "PETROV then sent REYES a photograph")
    _, got = _one(tmp_path, CALLS, [calls, photo])
    (p,) = got.partly
    assert p.paragraph_id == "para:gd1:1"
    assert p.sentences == ((CALLS, ("none of which lasted longer than five minutes,",)),)


def test_a_sentence_its_claims_say_whole_is_not_listed(tmp_path):
    whole = [
        _claim("The log shows 9 calls between PETROV and REYES in March.", "9 calls", "count"),
        _claim("None of the 9 calls lasted longer than five minutes.", "none of which", "absence"),
        _claim("PETROV sent REYES a photograph.", "PETROV then sent"),
    ]
    _, got = _one(tmp_path, CALLS, whole)
    assert got.partly == ()
    assert [u.paragraph_id for u in got.unclaimed] == ["para:gd1:2"]


def test_a_dropped_not_is_listed(tmp_path):
    text = "PETROV called REYES on March 5, and the phone holds no record of a reply."
    _, got = _one(
        tmp_path,
        text,
        [_claim("PETROV called REYES on March 5, and the phone holds a record of a reply.", text)],
    )
    assert "no record of a reply" in " ".join(got.partly[0].sentences[0][1])


def test_a_long_span_does_not_hide_a_sentence_its_claim_does_not_say(tmp_path):
    """A model may copy the whole paragraph as the span of one claim: every sentence then counted
    as used, and the call and the absence went missing in silence."""
    _, got = _one(tmp_path, P3, [_claim(QUOTE, P3)])
    listed = [s for u in got.unclaimed for s in u.sentences] + [
        s for p in got.partly for s, _ in p.sentences
    ]
    assert "REYES called PETROV at 9:05 p.m. that night." in listed
    assert "Neither of them wrote again." in listed
    assert not any(s.startswith("On March 12") for s in listed)


def test_a_case_proposed_before_paragraphs_were_read_whole_keeps_its_drops(tmp_path):
    """Before paragraphs were read across a page break, a proposal was logged under the id of
    each part; only the first part's was read here, so a drop on the second was lost."""
    conn, _ = _case(tmp_path)
    g, n = conn.execute(
        "SELECT govdoc_id, para_no FROM govdoc_paragraphs WHERE id = 'para:gd1:1'"
    ).fetchone()
    conn.execute(
        "UPDATE govdoc_paragraphs SET para_no = ?, page = 9, text = 'He left at noon.'"
        " WHERE id = 'para:gd1:2' AND govdoc_id = ?",
        (n, g),
    )
    drop = {"paragraph_id": "para:gd1:2", "index": None, "reason": "not valid JSON"}
    with conn:
        audit_log.append(
            conn,
            NOW,
            "system:claim-extractor",
            "claims.proposed",
            {"paragraphs": ["para:gd1:1", "para:gd1:2"], "drops": [drop]},
        )
    got = left_out(conn)
    assert [d.paragraph_id for d in got.dropped] == ["para:gd1:1"]
    assert got.dropped[0].why == ("the model's whole answer could not be used",)
    # proposed again since, whole: the old part's drop is no longer the latest
    with conn:
        audit_log.append(
            conn,
            NOW,
            "system:claim-extractor",
            "claims.proposed",
            {"paragraphs": ["para:gd1:1"], "drops": []},
        )
    assert left_out(conn).dropped == ()


def test_why_a_claim_waits_reads_its_paragraph_and_the_models_own_answer(tmp_path):
    conn, ex = _case(
        tmp_path,
        [
            _claim(QUOTE, "PETROV wrote to @northstar"),
            _claim("PETROV or REYES wrote again.", "Neither of them wrote again.", "event"),
            _claim("PETROV called REYES that night.", "REYES called PETROV at 9:05 p.m."),
        ],
        [],
    )
    quote, again, night = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).claims

    def why(c):
        return why_alone(conn, c.paragraph_id, c.text, c.claim_type)

    assert not why(quote)
    assert not waits_alone(conn, quote.paragraph_id, quote.text, quote.claim_type)
    assert [x.words for x in why(again).limits] == ["Neither of"]
    assert why(night).unclear
    assert why(night).points == ("that night",)


def test_a_claim_whose_type_code_changed_still_names_its_record(tmp_path):
    """The safe type asks for less than a communication claim must give, so the model's own type
    is the one read: a changed type never lets a claim past "Accept all"."""
    text = "On March 12, 2026, REYES called PETROV before the raid."
    conn, ex = _case(tmp_path, [_claim(text, "REYES called PETROV at 9:05 p.m.")], [])
    (c,) = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).claims
    assert c.claim_type is ClaimType.EVENT
    assert retyped(conn) == {c.id: Retyped("communication", "event", "before the raid")}
    assert why_alone(conn, c.paragraph_id, c.text, c.claim_type).unclear


def test_a_claim_moved_to_absence_is_asked_what_the_data_covers(tmp_path):
    text = "REYES stopped texting PETROV at 9:05 p.m. on March 3, 2026."
    conn, ex = _case(tmp_path, [_claim(text, text)], [])
    conn.execute(
        "UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:1'",
        (text + " The extraction data ends on March 5, 2026.",),
    )
    (c,) = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).claims
    assert c.claim_type is ClaimType.ABSENCE
    assert retyped(conn)[c.id].model == "communication"
    why = why_alone(conn, c.paragraph_id, c.text, c.claim_type)
    assert [x.words for x in why.limits] == ["extraction data ends on March 5"]


def test_a_document_added_again_is_not_read_until_it_is_proposed_again(tmp_path):
    """The same file gets the same paragraph ids, so what was read of the copy taken out was shown
    as what was read of the new one."""
    wrong = _claim("REYES called PETROV at 9:07 p.m.", "REYES called PETROV")
    conn, ex = _case(tmp_path, [_claim(QUOTE, "PETROV wrote"), wrong], [], [], [])
    conn.execute(
        "INSERT INTO govdocs (id, source_id, title, doc_kind)"
        " VALUES ('gd1', 'src:1', 'Affidavit', 'affidavit')"
    )
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    assert left_out(conn).dropped

    def take_out(source: str) -> None:
        with conn:
            audit_log.append(conn, NOW, "expert:T", "case.remove_file", {"source_id": source})

    before = left_out(conn)
    take_out("src:2")  # another file
    assert left_out(conn) == before
    conn.execute("DELETE FROM claims")
    take_out("src:1")
    got = left_out(conn)
    assert [u.paragraph_id for u in got.unread] == ["para:gd1:1", "para:gd1:2"]
    assert got == LeftOut(unread=got.unread)
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    got = left_out(conn)
    assert not got.unread and not got.dropped and len(got.unclaimed[0].sentences) == 3


def test_a_claim_whose_quote_end_code_moved_always_waits(tmp_path):
    """The document's words, but maybe not all of the message's: which it is, the examiner says."""
    said = 'On March 12, 2026 at 9:14 p.m., PETROV wrote to @northstar: "bring the rest."'
    conn, ex = _case(tmp_path, [_claim(said, "PETROV wrote to @northstar")], [])
    with conn:
        conn.execute(
            "UPDATE govdoc_paragraphs SET text = text || ? WHERE id = 'para:gd1:1'",
            (' PETROV wrote to @northstar "bring the rest" on March 12, 2026 at 9:14 p.m.',),
        )
    (c,) = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).claims
    assert c.text == said[:-2] + '".'
    why = why_alone(conn, c.paragraph_id, c.text, c.claim_type)
    assert why == Alone(quote_ends=("bring the rest",))
    assert waits_alone(conn, c.paragraph_id, c.text, c.claim_type)
    (payload,) = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'claims.proposed'"
    ).fetchone()
    assert json.loads(payload)["quote_ends"] == [
        {
            "paragraph_id": c.paragraph_id,
            "text": c.text,
            "model_text": said,
            "quotes": ["bring the rest"],
        }
    ]
    # the examiner's own wording is theirs
    assert not why_alone(conn, c.paragraph_id, c.text.replace("wrote", "sent"), c.claim_type)


def test_a_moved_quote_end_keeps_the_claims_other_marks(tmp_path):
    """The limits check needs the words the model read the claim from, found by its own text."""
    said = 'PETROV wrote "not home rn."'
    conn, ex = _case(tmp_path, [_claim(said, "Neither PETROV nor REYES wrote", "event")], [])
    with conn:
        conn.execute(
            "UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:1'",
            (
                'PETROV wrote "not home rn" on March 10, 2026. Neither PETROV nor REYES wrote'
                ' "not home rn" on March 12, 2026.',
            ),
        )
    (c,) = propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW).claims
    why = why_alone(conn, c.paragraph_id, c.text, c.claim_type)
    assert why.quote_ends == ("not home rn",)
    assert "Neither" in " ".join(x.words for x in why.limits)


# ---------------------------------------------------------------- half sentences not sent


def _cut_case(tmp_path):
    """Paragraph 1 stops inside a sentence and paragraph 2 opens in the middle of one."""
    conn, ex = _case(tmp_path, [_claim(QUOTE, "PETROV wrote to @northstar")], [])
    for pid, text in (
        ("para:gd1:1", P3 + " On March 14, 2026, REYES sent PETROV a photograph of the"),
        ("para:gd1:2", "truck and its plate.\nI believe there is probable cause."),
    ):
        conn.execute("UPDATE govdoc_paragraphs SET text = ?, label = 1 WHERE id = ?", (text, pid))
    conn.execute("UPDATE govdoc_paragraphs SET label = NULL WHERE id = 'para:gd1:2'")
    conn.commit()
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    return conn


def test_a_half_sentence_the_model_was_not_sent_is_listed_on_its_own(tmp_path):
    """It was in the job's message only, as a count."""
    got = left_out(_cut_case(tmp_path))
    assert [(w.paragraph_id, w.sentences) for w in got.withheld] == [
        ("para:gd1:1", ("On March 14, 2026, REYES sent PETROV a photograph of the",)),
        ("para:gd1:2", ("truck and its plate.",)),
    ]


def test_a_withheld_half_is_not_also_a_sentence_the_model_passed_over(tmp_path):
    """'No proposed claim' says the model read the sentence and gave nothing; it never had it."""
    got = left_out(_cut_case(tmp_path))
    listed = [s for u in got.unclaimed for s in u.sentences]
    assert "I believe there is probable cause." in listed
    assert not any("photograph" in s or "truck" in s for s in listed)


def test_a_paragraph_that_was_withheld_whole_is_listed(tmp_path):
    conn, ex = _case(tmp_path, [_claim(QUOTE, "PETROV wrote to @northstar")])
    text = "and was sent to the other phone."
    conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:2'", (text,))
    conn.commit()
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    got = left_out(conn)
    assert ("para:gd1:2", (text,)) in [(w.paragraph_id, w.sentences) for w in got.withheld]
    assert "para:gd1:2" not in [u.paragraph_id for u in got.unclaimed + got.unread]


def test_a_later_proposal_replaces_what_was_withheld(tmp_path):
    conn = _cut_case(tmp_path)
    conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:1'", (P3,))
    whole = "I believe there is probable cause."
    conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:2'", (whole,))
    conn.execute("DELETE FROM claims")
    conn.commit()
    ex = extract.create(conn, model=FakeModel(respond=lambda _: '{"claims": []}'), reuse=False)
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    assert left_out(conn).withheld == ()


def test_words_that_stand_for_something_said_earlier_are_listed_by_paragraph(tmp_path):
    """Most true claims missed on practice documents without links (2026-12-24) were proposed, with
    "VOSS's number" and no number. The list is a place to look: the claim is not held back."""
    text = "REYES's number called PETROV at 9:05 p.m. on March 12, 2026."
    conn, ex = _case(tmp_path, [_claim(text, "REYES's number called PETROV")], [])
    conn.execute(
        "UPDATE govdoc_paragraphs SET text = ? WHERE id = 'para:gd1:1'",
        (P3.replace("REYES called", "REYES's number called"),),
    )
    propose_claims(conn, ex, load_paragraphs(conn), lambda: NOW)
    got = left_out(conn)
    assert [(b.paragraph_id, b.words) for b in got.back] == [("para:gd1:1", ("REYES's number",))]
    assert not waits_alone(conn, "para:gd1:1", text, ClaimType.COMMUNICATION)

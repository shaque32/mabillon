"""The claim extraction check's own scoring (eval/probe/claim_extraction.py) and the affidavit
read check's reference parser (eval/probe/govdoc_read_check.py). No model is called."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from core.contracts import ClaimType, GoldClaim, Verdict
from eval.probe import claim_extraction as ce
from eval.probe.govdoc_read_check import diff_counts, reference_paragraphs, tokens

PARA = (
    '4. On March 12, 2026, at about 9:14 p.m., PETROV wrote to @northstar: "need 2 more by '
    'friday". The phrase "2 more" appears to refer to narcotics. PETROV did not call REYES.'
)


def gold(cid: str, text: str, para: int = 4) -> GoldClaim:
    return GoldClaim(
        claim_id=cid, page=1, para_no=para, text=text, claim_type=ClaimType.COMMUNICATION,
        cross_device=False, gold_verdict=Verdict.UNPROVEN, core_assumptions=(), key_evidence=(),
        trap=None, rationale="test", labeled_by="test",
        labeled_at=datetime(2026, 12, 15, tzinfo=UTC),
    )  # fmt: skip


def prop(text: str, ctype: str = "communication", para: str = "4", n: int = 1) -> ce.Proposal:
    return ce.Proposal("case03", f"claim:p:{n}", para, text, ctype, None)


def doc(*props: ce.Proposal) -> ce.CaseDoc:
    return ce.CaseDoc("case03", {"4": PARA}, list(props))


G = gold("C01", 'On March 12, 2026, PETROV wrote to @northstar: "need 2 more by friday".')


def test_a_split_claim_is_found_when_its_pieces_keep_every_anchor() -> None:
    d = doc(
        prop('PETROV wrote to @northstar: "need 2 more by friday".', n=1),
        prop(
            'PETROV wrote "need 2 more by friday" to @northstar on March 12, 2026.', "timing", n=2
        ),
    )
    [row] = ce.coverage([G], d)
    assert row["found"] and row["lost_anchors"] == {}


def test_a_lost_quote_date_or_paragraph_means_not_found() -> None:
    no_date = doc(prop('PETROV wrote to @northstar: "need 2 more by friday".'))
    assert ce.coverage([G], no_date)[0]["lost_anchors"] == {"numbers": ["12", "2026"],
                                                           "months": ["march"]}  # fmt: skip
    para_quote = doc(prop("On March 12, 2026, PETROV wrote to @northstar asking for more."))
    assert not ce.coverage([G], para_quote)[0]["found"]
    other_para = doc(prop(G.text, para="5"))
    assert not ce.coverage([G], other_para)[0]["found"]


def test_unrelated_pieces_cannot_pool_their_words() -> None:
    d = doc(
        prop("March 12, 2026 was a Thursday in the case timeline."),
        prop('@northstar used the words "need 2 more by friday" somewhere.'),
        prop("PETROV wrote to many people over the year."),
    )
    assert not ce.coverage([G], d)[0]["found"]


def test_one_proposal_may_count_toward_two_gold_claims_it_fits() -> None:
    g2 = gold("C02", 'PETROV wrote to @northstar "need 2 more by friday" on March 12, 2026.')
    d = doc(prop(G.text))
    assert [r["found"] for r in ce.coverage([G, g2], d)] == [True, True]


def test_grounding_flags_quotes_names_and_handles_not_in_the_document() -> None:
    p = prop('SOKOLOV wrote to @southstar: "need 3 more".')
    f = ce.flags(p, PARA, PARA)
    assert "grounding:quote:need 3 more" in f
    assert "grounding:number:3" in f
    assert "grounding:id:@southstar" in f
    assert "grounding:name:SOKOLOV" in f
    assert not [x for x in ce.flags(prop(G.text), PARA, PARA) if x.startswith("grounding")]


def test_dropped_hedge_and_negation_are_flagged_from_the_span() -> None:
    span = ce.Proposal("case03", "c", "4", "PETROV called REYES.", "communication",
                       "PETROV did not call REYES.")  # fmt: skip
    assert "negation:not" in ce.flags(span, PARA, PARA)
    timed = prop("At 9:14 p.m. on March 12, 2026, PETROV wrote to @northstar.")
    assert "qualifier:about" in ce.flags(timed, PARA, PARA)


def test_meaning_in_a_code_checkable_type_is_flagged() -> None:
    p = prop('The phrase "2 more" refers to narcotics.', "communication")
    assert any(f.startswith("type:communication-says-meaning") for f in ce.flags(p, PARA, PARA))
    ok = prop('The phrase "2 more" refers to narcotics.', "content_meaning")
    assert not any(f.startswith("type:") for f in ce.flags(ok, PARA, PARA))


def test_a_message_named_only_as_the_message_is_flagged_vague() -> None:
    vague = prop("The message to @northstar was sent on March 12, 2026.", "timing")
    assert "vague:the message" in ce.flags(vague, PARA, PARA)
    quoted = prop('The message "need 2 more by friday" was sent on March 12, 2026.', "timing")
    assert not any(f.startswith("vague") for f in ce.flags(quoted, PARA, PARA))


def test_bars_need_every_proposal_graded(tmp_path: Path) -> None:
    d = ce.CaseDoc("x4z", {"4": PARA}, [ce.Proposal("x4z", "c1", "4", G.text, "communication",
                                                    None)])  # fmt: skip
    (tmp_path / "x4z").mkdir()
    (tmp_path / "x4z" / "gold.jsonl").write_text(G.model_dump_json() + "\n", encoding="utf-8")
    res = ce.score([d], {}, tmp_path)
    assert res["fresh"]["B1"]["pass"] and "B6" not in res["fresh"]
    grade = {"case": "x4z", "para": "4", "text": G.text, "stated": True, "checkable": True,
             "qualifiers_kept": True, "type_safe": True, "self_contained": True}  # fmt: skip
    gfile = tmp_path / "grades.jsonl"
    gfile.write_text(json.dumps(grade) + "\n", encoding="utf-8")
    res = ce.score([d], ce.load_grades(gfile), tmp_path)
    assert all(res["fresh"][b]["pass"] for b in ("B3", "B4", "B5", "B6"))


def test_case02_is_never_scored() -> None:
    assert "case02" not in ce.CASES and "case02" not in ce.BAR_CASES


def test_reference_paragraphs_and_word_diffs() -> None:
    txt = "CAPTION\n1. First line\ncontinues here.\n\nHEADING\n2. Second.\nmore\n"
    ref = reference_paragraphs(txt)
    assert ref == {
        "1": ["1.", "First", "line", "continues", "here."],
        "2": ["2.", "Second.", "more"],
    }
    assert diff_counts(ref["1"], ["1.", "First", "17", "line", "continues", "here."]) == {
        "missing_words": 0,
        "extra_words": 1,
    }
    assert tokens("over-\nlap “x”") == ["over-lap", '"x"']

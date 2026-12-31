"""The claim extraction check's own scoring (eval/probe/claim_extraction.py) and the affidavit
read check's reference parser (eval/probe/govdoc_read_check.py). No model is called."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.contracts import ClaimType, GoldClaim, Verdict
from eval.probe import claim_extraction as ce
from eval.probe.govdoc_read_check import (
    diff_counts,
    reference_paragraphs,
    reference_unnumbered,
    tokens,
)
from eval.synthetic import govdocs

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
    grade = {"case": "x4z", "para": "4", "text": G.text, "claim_type": "communication",
             "stated": True, "checkable": True, "qualifiers_kept": True, "type_safe": True,
             "self_contained": True}  # fmt: skip
    gfile = tmp_path / "grades.jsonl"
    gfile.write_text(json.dumps(grade) + "\n", encoding="utf-8")
    res = ce.score([d], ce.load_grades(gfile), tmp_path)
    assert all(res["fresh"][b]["pass"] for b in ("B3", "B4", "B5", "B6"))


GRADES = {"stated": True, "checkable": True, "qualifiers_kept": True, "type_safe": True,
          "self_contained": True}  # fmt: skip
ALL_BARS = ("B1", "B2", "B3", "B4", "B5", "B6")


def _fresh_run(tmp_path: Path, held: tuple[str, ...], gold: tuple[str, ...], **more) -> dict:
    """A run's folder with one database per document held, scored from the command line."""
    out = tmp_path / "run"
    out.mkdir()
    cases, grades = {}, []
    for name in gold:
        (tmp_path / "gold" / name).mkdir(parents=True)
        (tmp_path / "gold" / name / "gold.jsonl").write_text(G.model_dump_json() + "\n")
    for name in held:
        with closing(sqlite3.connect(out / f"{name}.db")) as c:
            c.executescript(
                "CREATE TABLE govdoc_paragraphs(id,label,text,para_no,page,govdoc_id);"
                "CREATE TABLE claims(id,paragraph_id,text,claim_type);"
                "CREATE TABLE audit_log(action,payload_json);"
                "CREATE TABLE model_calls(seq,subject_json,raw_output);"
            )
            c.execute("INSERT INTO govdoc_paragraphs VALUES('p','4',?,1,1,'g')", (PARA,))
            c.execute("INSERT INTO claims VALUES('c1','p',?,'communication')", (G.text,))
            c.commit()
        cases[name] = {"db": f"{name}.db", "sha256": ce.sha256_of(out / f"{name}.db")}
        grades.append({"case": name, "para": "4", "text": G.text,
                       "claim_type": "communication", **GRADES})  # fmt: skip
    (out / "run.json").write_text(json.dumps({"model": "made-up", "cases": cases, **more}))
    (out / "g.jsonl").write_text("\n".join(map(json.dumps, grades)))
    assert ce.main(["score", "--out", str(out), "--grades", str(out / "g.jsonl"),
                    "--extra-gold", str(tmp_path / "gold")]) == 0  # fmt: skip
    return json.loads((out / "score.json").read_text())["fresh"]


def test_a_whole_fresh_run_passes(tmp_path: Path) -> None:
    res = _fresh_run(tmp_path, ("n1", "n2"), ("n1", "n2"), asked=["n1", "n2"])
    assert res["missing_cases"] == [] and all(res[b]["pass"] for b in ALL_BARS)


@pytest.mark.parametrize(
    ("gold", "more"),
    [
        (("n1", "n2", "n3"), {}),  # an older run, which does not say what it was asked for
        (("n1",), {"asked": ["n1", "n2", "n3"]}),  # a run that stopped, and a short gold folder
        (("n1", "n3"), {"asked": ["n1", "n2"]}),
    ],
)
def test_a_fresh_run_that_lacks_a_document_passes_no_bar(tmp_path: Path, gold, more) -> None:
    res = _fresh_run(tmp_path, ("n1",), gold, **more)
    assert res["cases"] == ["n1"] and res["missing_cases"] == ["n2", "n3"]
    assert [res[b]["pass"] for b in ALL_BARS] == [False] * 6
    md = (tmp_path / "run" / "score.md").read_text()
    assert "NO BAR CAN PASS: case(s) not scored: n2, n3" in md


def test_a_run_of_the_evals_own_cases_asks_for_no_fresh_document() -> None:
    d = ce.CaseDoc("case03", {"4": PARA}, [prop(G.text)])
    res = ce.score([d], {}, None, ["case03", "case04"])
    assert res["fresh"] == {"cases": [], "missing_cases": []}


@pytest.mark.parametrize("answer", ["no", "false", 0, 1, None, "absent"])
def test_a_grade_that_is_not_true_or_false_is_refused(tmp_path: Path, answer) -> None:
    grade = {"case": "n1", "para": "4", "text": G.text, "claim_type": "communication", **GRADES}
    grade["stated"] = answer
    if answer == "absent":
        del grade["stated"]
    path = tmp_path / "g.jsonl"
    path.write_text(json.dumps(grade) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="g.jsonl:1: stated: give true or false"):
        ce.load_grades(path)


def test_run_json_keeps_every_document_a_stopped_run_was_asked_for(tmp_path: Path) -> None:
    ce.asked_for(tmp_path, {"model": "m"}, ["n1", "n2"])
    assert json.loads((tmp_path / "run.json").read_text())["asked"] == ["n1", "n2"]
    header = {"model": "m"}
    ce.asked_for(tmp_path, header, ["n2"])  # gone on with, one document left off
    assert header["asked"] == ["n1", "n2"]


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


# ---------------------------------------------------------------- Claude review of #298 (1.0.2)


def test_a_name_kept_in_ordinary_capitals_is_kept() -> None:
    p = prop('On March 12, 2026, Petrov wrote to @northstar: "need 2 more by friday".')
    (row,) = ce.coverage([G], doc(p))
    assert row["found"] and "names" not in row["lost_anchors"]


def test_a_dropped_contraction_negation_is_flagged() -> None:
    span = ce.Proposal("case03", "c", "4", "PETROV called REYES.", "communication",
                       "PETROV didn't call REYES.")  # fmt: skip
    assert "negation:n't" in ce.flags(span, PARA, PARA)
    kept = ce.Proposal("case03", "c", "4", "PETROV didn't call REYES.", "communication",
                       "PETROV didn't call REYES.")  # fmt: skip
    assert not any(f.startswith("negation") for f in ce.flags(kept, PARA, PARA))


def test_bars_fail_when_a_bar_case_is_missing() -> None:
    d = ce.CaseDoc("case03", {"4": PARA}, [prop(G.text)])
    res = ce.score([d], {})
    assert res["bars"]["B1"]["missing_cases"] == ["case04", "case05", "case06"]
    assert not res["bars"]["B1"]["pass"]


def test_a_document_without_gold_is_refused(tmp_path: Path) -> None:
    d = ce.CaseDoc("x4y", {"4": PARA}, [prop(G.text)])
    with pytest.raises(SystemExit, match="no gold"):
        ce.score([d], {}, tmp_path)


def test_a_model_without_a_price_is_refused() -> None:
    class Unpriced:
        name, sha256, params, where = "claude-unknown-9", "", {}, "cloud"

    with pytest.raises(SystemExit, match="no price"):
        ce.Capped(Unpriced(), 1.0)


def test_doc_names_may_not_reuse_an_eval_case(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("MABILLON_ANTHROPIC_API_KEY", "not-a-key")
    for name in ("case01", "case02x"):
        with pytest.raises(SystemExit, match="eval case's name"):
            ce.main(["run", "--out", str(tmp_path), "--cases", "", "--max-usd", "1",
                     "--doc", f"{name}=x.pdf"])  # fmt: skip


def test_reference_paragraph_ends_at_unnumbered_text_after_a_blank_line() -> None:
    txt = "2. Next.[1]\n\nWHEREFORE, the affiant asks.\nSworn this day.\n"
    assert reference_paragraphs(txt) == {"2": ["2.", "Next."]}


# ---------------------------------------------------------------- Grok review of #298 (1.0.3)


class _MeteredFake:
    """A priced stand-in for eval.bench.cloud_steps.Metered: each call costs $0.30."""

    name, sha256, params, where = "claude-opus-5-5", "0" * 64, None, "cloud"

    def __init__(self) -> None:
        self.calls = 0

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        from core.llm.runtime import ModelOutput

        self.calls += 1
        raw = '{"claims": []}'
        return ModelOutput(raw_text=raw, parsed={"claims": []}, error=None, prompt_tokens=1)

    def request(self, prompt, schema):  # noqa: ANN001, ANN201
        return {"prompt": prompt}

    def usage(self) -> dict[str, float]:
        return {"calls": self.calls, "cost_usd": round(0.30 * self.calls, 2)}


def test_the_spend_cap_stops_a_case_through_the_real_extractor(tmp_path: Path) -> None:
    """1.0.2's cap raised a plain RuntimeError, which call_model turns into a dropped output:
    a capped case looked like a case where the model proposed nothing."""
    model = ce.Capped(_MeteredFake(), max_usd=1.0)  # room for 3 calls; case03 has more paras
    with pytest.raises(ce.SpendCapReached, match="spend cap"):
        ce.run(["case03"], model, tmp_path, {"model": "claude-opus-5-5"})
    assert not (tmp_path / "case03.db").exists()
    assert (tmp_path / "case03.db.aborted").exists()
    assert not (tmp_path / "run.json").exists()  # nothing finished, nothing listed


class _Answers(_MeteredFake):
    """A priced fake whose answers come from `answer` (raise to fail the call)."""

    def __init__(self, answer) -> None:  # noqa: ANN001
        super().__init__()
        self.answer = answer

    def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
        from core.llm.runtime import ModelOutput

        self.calls += 1
        raw = self.answer()
        return ModelOutput(raw_text=raw, parsed=None, error=None, prompt_tokens=1)


def _raises() -> str:
    raise ConnectionError("overloaded")


@pytest.mark.parametrize(
    ("answer", "why"), [(lambda: "", "model returned nothing"), (_raises, "model call failed")]
)
def test_a_case_with_a_failed_model_call_is_cut_off_not_scored(tmp_path: Path, answer, why) -> None:
    """1.0.3 matched only the words "model call failed:", so an empty answer (BadModelOutput
    "model returned nothing", also kind "error") was scored as 'proposed nothing'."""
    model = ce.Capped(_Answers(answer), max_usd=100.0)
    with pytest.raises(ce.CaseCutOff, match=why):
        ce.run(["case03"], model, tmp_path, {"model": "claude-opus-5-5"})
    assert (tmp_path / "case03.db.aborted").exists() and not (tmp_path / "case03.db").exists()
    assert not (tmp_path / "run.json").exists()
    with pytest.raises(SystemExit, match="no run.json"):
        ce.listed_dbs(tmp_path)


def test_an_unreadable_database_counts_as_a_failed_case(tmp_path: Path) -> None:
    db = tmp_path / "case03.db"
    db.write_text("not a database", encoding="utf-8")
    with pytest.raises(ce.CaseCutOff, match="not readable"):
        ce._stop_on_failed_calls(db, [])
    assert (tmp_path / "case03.db.aborted").exists()


def test_cases_outside_the_eval_set_are_refused(tmp_path: Path, monkeypatch) -> None:
    import core.llm.cloud as cloud

    monkeypatch.setattr(cloud, "load_config", lambda: (_ for _ in ()).throw(AssertionError))
    with pytest.raises(SystemExit, match="only case01"):
        ce.main(["run", "--out", str(tmp_path / "o"), "--cases", "case99", "--max-usd", "1"])


def test_every_bar_fails_when_a_bar_case_is_missing(tmp_path: Path) -> None:
    d = ce.CaseDoc("case03", {"4": PARA}, [prop(G.text)])
    gfile = tmp_path / "g.jsonl"
    gfile.write_text(json.dumps({"case": "case03", "para": "4", "text": G.text,
                                 "claim_type": "communication", "stated": True,
                                 "checkable": True, "qualifiers_kept": True, "type_safe": True,
                                 "self_contained": True}) + "\n", encoding="utf-8")  # fmt: skip
    bars = ce.score([d], ce.load_grades(gfile))["bars"]
    assert bars["missing_cases"] == ["case04", "case05", "case06"]
    assert [bars[b]["pass"] for b in ("B1", "B2", "B3", "B4", "B5", "B6")] == [False] * 6
    assert "case04" in bars["not_passing_because"]


def test_missing_cases_are_reported_when_no_bar_case_was_scored() -> None:
    d = ce.CaseDoc("case01", {"4": PARA}, [prop(G.text)])
    res = ce.score([d], {})
    assert res["bars"]["missing_cases"] == list(ce.BAR_CASES)
    assert "B1" not in res["bars"]
    assert "not scored" in ce.markdown(res, "t")


def test_a_grade_matches_only_the_claim_type_it_was_graded_for(tmp_path: Path) -> None:
    d = ce.CaseDoc("x4z", {"4": PARA}, [ce.Proposal("x4z", "c1", "4", G.text, "timing", None)])
    (tmp_path / "x4z").mkdir()
    (tmp_path / "x4z" / "gold.jsonl").write_text(G.model_dump_json() + "\n", encoding="utf-8")
    grade = {"case": "x4z", "para": "4", "text": G.text, "claim_type": "communication",
             "stated": True, "checkable": True, "qualifiers_kept": True, "type_safe": True,
             "self_contained": True}  # fmt: skip
    gfile = tmp_path / "g.jsonl"
    gfile.write_text(json.dumps(grade) + "\n", encoding="utf-8")
    res = ce.score([d], ce.load_grades(gfile), tmp_path)
    assert res["fresh"]["graded"] == "0/1" and "B4" not in res["fresh"]
    del grade["claim_type"]
    gfile.write_text(json.dumps(grade) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="claim_type"):
        ce.load_grades(gfile)


def test_score_reads_only_databases_run_json_lists(tmp_path: Path) -> None:
    (tmp_path / "case03.db").write_bytes(b"run db")
    with pytest.raises(SystemExit, match="no run.json"):
        ce.listed_dbs(tmp_path)
    ce.record(tmp_path, {"model": "claude-opus-5-5"}, "case03", {"proposed": 1})
    assert ce.listed_dbs(tmp_path) == ["case03"]
    (tmp_path / "case04.db").write_bytes(b"a leftover")
    with pytest.raises(SystemExit, match="case04.db not listed"):
        ce.listed_dbs(tmp_path)
    (tmp_path / "case04.db").unlink()
    (tmp_path / "case03.db").write_bytes(b"swapped after the run")
    with pytest.raises(SystemExit, match="recorded sha256"):
        ce.listed_dbs(tmp_path)


def test_an_unlisted_pdf_is_refused_before_any_model_is_built(tmp_path: Path, monkeypatch) -> None:
    import core.llm.cloud as cloud

    def no_model(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise AssertionError("a model was built")

    monkeypatch.setattr(cloud, "load_config", no_model)
    monkeypatch.setattr(cloud, "ClaudeModel", no_model)
    pdf = tmp_path / "real.pdf"
    pdf.write_bytes(b"%PDF-1.4 not a pinned document")
    for name in ("x4a", "x9z"):
        with pytest.raises(SystemExit, match="not an allowed fresh document"):
            ce.main(["run", "--out", str(tmp_path / "o"), "--cases", "", "--max-usd", "1",
                     "--doc", f"{name}={pdf}"])  # fmt: skip
    assert not (tmp_path / "o").exists()


def test_the_second_arm_sends_only_what_links_change(tmp_path: Path, monkeypatch) -> None:
    """Both arms are proposed as cloud cases. The second reuses each answer the first got to the
    same prompt, so it pays for the links call and for the paragraphs that got a link."""
    from types import SimpleNamespace

    from core.claims import extract

    monkeypatch.setattr(extract, "load_prompt", lambda _name: "Claims of\n{paragraph}\n{place}")

    class Model(_Answers):
        params = SimpleNamespace(endpoint="test", as_record=lambda: {"where": "cloud"})
        sent: list[str] = []

        def generate_json(self, prompt, schema, params=None):  # noqa: ANN001, ANN201
            self.answer = lambda: json.dumps({schema["required"][0]: []})
            return super().generate_json(prompt, schema, params)

        def request(self, prompt, schema):  # noqa: ANN001, ANN201
            self.sent.append(prompt)
            return {"prompt": prompt}

    pdf = next(iter(govdocs.FIXTURES.values()))(tmp_path / "doc").read_bytes()
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    model = Model(None)
    one = ce.propose_pdf(model, "n0", pdf, first)
    assert one["usage"]["calls"] == len(model.sent) >= 1
    links = Model(None)
    its = ce.Reused(links, first / "n0.db")
    two = ce.propose_pdf(its, "n0", pdf, second, "Links of\n{document}")
    assert its.reused == one["usage"]["calls"]
    assert two["usage"]["calls"] == 1  # the links call alone


def test_the_second_arm_needs_its_signed_prompt_and_the_first_arms_documents(tmp_path) -> None:
    first = tmp_path / "a"
    first.mkdir()
    with pytest.raises(SystemExit, match="no run.json"):
        ce.main(["run", "--out", str(tmp_path / "b"), "--cases", "", "--max-usd", "1",
                 "--links-from", str(first)])  # fmt: skip
    assert not (tmp_path / "b").exists()


def test_the_pinned_fresh_documents_pass_the_allowlist() -> None:
    base = Path("/mnt/project-files/baker/validation/claim-extraction/2026-12-15/fresh-docs")
    if not base.exists():
        pytest.skip("fresh documents live in project files, not the repo")
    for name in ("x4a", "x4b"):
        assert ce.check_fresh_doc(name, base / name / "affidavit.pdf")


def test_the_sealed_remeasure_pdfs_pass_the_allowlist() -> None:
    """Hash check only: check_fresh_doc reads the bytes, never parses the PDF."""
    base = Path(
        "/mnt/project-files/baker/validation/claim-extraction/remeasure-set-SEALED-unopened"
    )
    if not base.exists():
        pytest.skip("the sealed set lives in project files, not the repo")
    names = [n for n in ce.FRESH_DOCS if n not in ("x4a", "x4b")]
    assert names[:6] == ["d1", "d2", "d3", "d4", "d5", "d6"]
    for name in names[:6]:
        assert ce.check_fresh_doc(name, base / name / "document.pdf")


def test_unlabeled_text_may_hold_only_the_references_unnumbered_words() -> None:
    txt = "CAPTION LINE\n1. Body words here.\n\nSworn before me.\n[1] A footnote.\n"
    out = reference_unnumbered(txt)
    assert {"caption", "line", "sworn", "before", "me", "1", "a", "footnote"} <= out
    assert not {"body", "words", "here"} & out

"""What verify-bundle alone catches: forged cases whose hashes, digests and log all agree.

Each case here is made as somebody with the whole program could make it: its log chains, its
digests are the ones its rows give, and its bundle holds the report its rows render. Only the
check a test names stands between it and a clean result, so each test fails when that check is
taken out. The honest twin of each case passes, so none fails for another reason.

Synthetic case01 and the demo case; no model."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import pytest

import eval.run_pipeline as rp
from core import pipeline
from core.audit import invariants, quotes
from core.audit import stance as stance_mod
from core.bundle import export
from core.bundle import verify as verify_mod
from core.bundle.verify import FAIL, PASS, _override_support, verify_bundle
from core.casework import cases
from core.contracts import EvidenceStatus, GoldClaim, ProvenanceTier, Stance, Verdict
from core.db import connect
from core.review import actions, audit_log
from core.review.redecide import redecide
from eval import demo
from eval.pipeline_fakes import FAKE_REVIEW_RUN, FAKE_STANCE_RUN, FakeReviewer, PhraseLabeler
from eval.simulated_expert import GoldKey
from tests.test_cloud import FakeCloud, _Quoter
from tests.test_near_miss import _answer, _case, _verdict, _verified

WHO = "expert:Test Expert"


def _fails(conn, folder: Path, monkeypatch) -> list[str]:  # noqa: ANN001
    """What verify-bundle finds wrong with this case's bundle. The export's own check is off, as
    a forger's would be."""
    out = folder / "forged.zip"
    out.unlink(missing_ok=True)
    with monkeypatch.context() as m:
        m.setattr(verify_mod, "verify_data", lambda _data: [])
        export.export_bundle(conn, out, WHO, counsel_confirmed=True, include="all")
    findings = verify_bundle(out)
    assert any(f.check == "audit log" and f.level == PASS for f in findings)
    return [f"{f.check}: {f.detail}" for f in findings if f.level == FAIL]


def _unlocked(conn: sqlite3.Connection, folder: Path) -> sqlite3.Connection:
    """A copy without the triggers that keep the log and the reviews append-only."""
    copy = sqlite3.connect(folder / "copy.db")
    conn.backup(copy)
    for (name,) in copy.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
        copy.execute(f'DROP TRIGGER "{name}"')
    return copy


def _rechain(conn: sqlite3.Connection) -> None:
    """The log's hashes made to fit its entries again."""
    prev = ""
    for seq, at, actor, action, payload in conn.execute(
        "SELECT seq, at_utc, actor, action, payload_json FROM audit_log ORDER BY seq"
    ).fetchall():
        h = audit_log.entry_hash(prev, at, actor, action, payload)
        conn.execute("UPDATE audit_log SET prev_hash = ?, hash = ? WHERE seq = ?", (prev, h, seq))
        prev = h
    conn.commit()


# ---------------------------------------------------------------- labels and their quotes


class _Relabels:
    """A labeler whose stored answers say one thing and whose labels say another."""

    def __init__(self, base: object, stance: Stance | None) -> None:
        self.base, self.stance = base, stance

    def __getattr__(self, name: str) -> object:
        return getattr(self.base, name)

    def label(self, assumption, candidate):  # noqa: ANN001, ANN201
        got = self.base.label(assumption, candidate)
        return got.model_copy(update={"stance": self.stance}) if got and self.stance else got


@pytest.mark.parametrize("said", [None, Stance.CONTRADICTS])
def test_a_label_the_model_never_gave_fails(tmp_path, monkeypatch, said):
    conn = rp.build_case("case01", tmp_path / "case01.db")
    gold = rp.load_jsonl(rp.gold_path("case01"), GoldClaim)
    model = _Quoter(FakeCloud([]))  # it answers "supports" on every record
    model.why = "the record names the account"
    comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    labeler = stance_mod.create(conn, cloud_model=model)
    comps.labeler = _Relabels(labeler, said)
    comps.model_runs = (
        *[m for m in comps.model_runs if m.purpose != "stance"],
        *labeler.model_runs,
    )
    pipeline.run_audit(conn, comps, claim_ids=[gold[0].claim_id])
    fails = _fails(conn, tmp_path, monkeypatch)
    conn.close()
    if said is None:
        assert fails == []
    else:
        assert fails and all("no stored model answer gives this label" in f for f in fails)


class _QuotesOurWords(PhraseLabeler):
    """Quotes "call from", which Mabillon writes in every call's line."""

    def label(self, assumption, candidate):  # noqa: ANN001, ANN201
        got = super().label(assumption, candidate)
        ours = candidate.record_id.startswith("call:")
        return got.model_copy(update={"quote": "call from"}) if ours else got


@pytest.mark.parametrize("ours", [False, True])
def test_a_quote_of_only_our_own_words_fails(tmp_path, monkeypatch, ours):
    conn = rp.build_case("case01", tmp_path / "case01.db")
    gold = rp.load_jsonl(rp.gold_path("case01"), GoldClaim)
    comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    comps.labeler = _QuotesOurWords() if ours else PhraseLabeler()
    comps.model_runs = (*comps.model_runs, FAKE_STANCE_RUN)
    with monkeypatch.context() as m:  # the audit that stored them did not check it
        m.setattr(quotes, "cites_record", lambda *_a: True)
        m.setattr(invariants, "_takes_in_own", lambda *_a: True)
        pipeline.run_audit(conn, comps)
    calls = conn.execute(
        "SELECT COUNT(*) FROM evidence_items WHERE quote = 'call from'"
    ).fetchone()[0]
    assert bool(calls) is ours
    fails = _fails(conn, tmp_path, monkeypatch)
    conn.close()
    assert len(fails) == calls
    assert all("its quote is not found word for word in call:" in f for f in fails), fails


# ---------------------------------------------------------------- what a verdict was decided on


def test_an_answer_given_after_the_verdict_does_not_count_against_it(tmp_path):
    """The verdict in the bundle is the one the rules gave before the expert answered."""
    conn = _case(tmp_path)
    _answer(conn)
    assert _verdict(conn) is Verdict.UNPROVEN and _verified(conn) == [PASS]
    redecide(conn, WHO)
    assert _verdict(conn) is Verdict.CONTRADICTED and _verified(conn) == [PASS]
    conn.close()


def test_the_ai_reviewers_dismissal_is_not_read_as_an_experts(tmp_path, monkeypatch):
    """C03 counts 13 messages. An expert's dismissal of one disputes the count (rule 2d); the AI
    reviewer's does not, in the audit and in the bundle alike."""
    conn = rp.build_case("case01", tmp_path / "case01.db")
    gold = GoldKey(rp.load_jsonl(rp.gold_path("case01"), GoldClaim))
    comps = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    comps.reviewer = FakeReviewer(False)
    comps.reviewable = lambda item: True
    comps.model_runs = (*comps.model_runs, FAKE_REVIEW_RUN)
    pipeline.run_audit(conn, comps, claim_ids=["C03"])
    items = [
        i
        for (i,) in conn.execute(
            "SELECT e.id FROM evidence_items e JOIN assumptions a ON a.id = e.assumption_id"
            " JOIN check_results k ON k.assumption_id = a.id AND k.check_name = 'count'"
            " WHERE instr(k.record_ids_json, '\"' || e.record_id || '\"') ORDER BY e.id"
        )
    ]
    actions.decide_evidence(conn, items[0], EvidenceStatus.ACCEPTED, WHO, "his")
    redecide(conn, WHO)
    left = {
        s
        for (s,) in conn.execute(
            "SELECT status FROM evidence_reviews WHERE reviewer_kind = 'ai' AND evidence_id != ?",
            (items[0],),
        )
    }
    assert len(items) == 12 and left == {"dismissed"}
    assert _current(conn, "C03") == "supported"
    assert _fails(conn, tmp_path, monkeypatch) == []
    actions.decide_evidence(conn, items[1], EvidenceStatus.DISMISSED, WHO, "not this chat")
    redecide(conn, WHO)
    assert _current(conn, "C03") == "unproven"
    assert _fails(conn, tmp_path, monkeypatch) == []
    conn.close()


def _current(conn, claim_id: str) -> str:  # noqa: ANN001
    run_id = pipeline.view_run(conn)["run_id"]
    d = pipeline.load_verdict(conn, claim_id, run_id)
    assert d is not None
    return d.verdict.value


# ---------------------------------------------------------------- the expert's own decisions


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("guards-demo")
    demo.reset(root)
    return root


@pytest.fixture
def overridden(built, tmp_path):  # noqa: ANN001, ANN201
    """The demo's C06, its support accepted and its verdict overridden to Supported on it."""
    out = tmp_path / "demo"
    shutil.copytree(built, out)
    (case,) = cases.list_cases(demo.cases_dir(out))
    conn = connect(case.db)
    run = pipeline.view_run(conn)
    support = [
        x.id
        for x in pipeline.load_evidence(conn, run["manifest"]["C06"]["evidence"])
        if x.stance is Stance.SUPPORTS
    ]
    for i in support:
        actions.decide_evidence(conn, i, EvidenceStatus.ACCEPTED, WHO, "Read it myself.")
    actions.override_verdict(conn, "C06", Verdict.SUPPORTED, WHO, "Read the thread myself.")
    copy = _unlocked(conn, tmp_path)
    conn.close()
    yield copy, support
    copy.close()


def test_a_review_signed_with_another_experts_name_fails(overridden, tmp_path, monkeypatch):
    conn, support = overridden
    assert _fails(conn, tmp_path, monkeypatch) == []
    n = conn.execute(
        "UPDATE evidence_reviews SET reviewer = 'expert:Somebody Else'"
        " WHERE evidence_id = ? AND reviewer = ?",
        (support[0], WHO),
    ).rowcount
    conn.commit()
    fails = _fails(conn, tmp_path, monkeypatch)
    assert n and len(fails) == n
    assert all("not the evidence item, expert or time the log recorded" in f for f in fails)


@pytest.mark.parametrize("status", ["dismissed", "open"])
def test_an_override_on_support_the_expert_did_not_accept_fails_the_bundle(
    overridden, tmp_path, monkeypatch, status
):
    """The review and its log entry both say the item was not accepted, so they agree; the
    override to Supported still cites it."""
    conn, support = overridden
    changed = 0
    for seq, text in conn.execute(
        "SELECT seq, payload_json FROM audit_log WHERE action = 'evidence.decide'"
    ).fetchall():
        p = json.loads(text)
        if p["evidence_id"] == support[0] and p["status"] == "accepted":
            p["status"] = status
            text = json.dumps(p, ensure_ascii=False, sort_keys=True)
            conn.execute("UPDATE audit_log SET payload_json = ? WHERE seq = ?", (text, seq))
            conn.execute(
                "UPDATE evidence_reviews SET status = ? WHERE id = ?", (status, p["review_id"])
            )
            changed += 1
    _rechain(conn)
    assert changed == 1
    (fail,) = _fails(conn, tmp_path, monkeypatch)
    assert "verdicts: C06: an override to Supported cites evidence an expert had not" in fail


@pytest.mark.parametrize(
    ("column", "value"),
    [
        *(("stance", s.value) for s in Stance if s is not Stance.SUPPORTS),
        ("tier", ProvenanceTier.DERIVED.value),
        ("tier", ProvenanceTier.INFERRED.value),
    ],
)
def test_an_override_cites_only_support_on_an_observed_record(overridden, column, value):
    """An accepted item that does not support the claim, or is not a record as the phone held
    it, is no ground for an expert's Supported."""
    conn, _support = overridden
    log = verify_mod._log(conn)
    items = pipeline.view_run(conn)["manifest"]["C06"]
    (seq, actor, p) = next((s, a, p) for s, _t, a, act, p in log if act == "verdict.override")
    made = [(actor, "verdict.override", {**p, "_seq": seq})]
    assert _override_support(conn, log, items, made) is None
    cited = p["cited_evidence_ids"][0]
    conn.execute(f"UPDATE evidence_items SET {column} = ? WHERE id = ?", (value, cited))
    why = _override_support(conn, log, items, made)
    assert why is not None and "had not accepted as observed support" in why

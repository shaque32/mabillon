"""Validation v6's examiner step (plan amendment 2, eval/validation/score_examiner.py)."""

# ruff: noqa: F811  (the shared `scored` fixture is imported by name)
from __future__ import annotations

import hashlib
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.contracts import EvidenceStatus, Stance, Verdict
from core.db import connect
from core.pipeline import last_run, load_evidence
from core.review import actions
from core.review.redecide import redecide
from eval.validation import score_examiner, score_hickman
from eval.validation.card import rate
from tests.test_validation_score import scored  # noqa: F401  # the shared synthetic run

EXAMINER = "expert:Blind Examiner"


@pytest.fixture
def case(scored, tmp_path) -> Path:
    """The case as the examiner receives it: the published results.zip's case.db."""
    run, _ = scored
    out = tmp_path / "handed" / "case.db"
    out.parent.mkdir()
    with zipfile.ZipFile(run / "results.zip") as z:
        out.write_bytes(z.read("case.db"))
    return out


def _gold(claim: str, verdict: str) -> SimpleNamespace:
    return SimpleNamespace(claim_id=claim, gold_verdict=Verdict(verdict))


def _said(claim: str, verdict: str) -> SimpleNamespace:
    return SimpleNamespace(claim_id=claim, verdict=Verdict(verdict))


def _review(case: Path, claim: str, status: EvidenceStatus, stance: Stance | None = None) -> int:
    n = 0
    with closing(connect(case)) as conn:
        run = last_run(conn)
        for e in load_evidence(conn, run["manifest"][claim]["evidence"]):
            if e.stance is Stance.IRRELEVANT or (stance and e.stance is not stance):
                continue
            actions.decide_evidence(conn, e.id, status, EXAMINER, "I read the record.")
            n += 1
    return n


def _score(scored, tmp_path, reviewed: Path | None, monkeypatch, plan: str = "v6") -> dict:  # noqa: ANN001
    monkeypatch.setattr(score_examiner.examiner_step, "__defaults__", (3,))  # a 3-claim key
    run, _ = scored
    base = run.parent
    return score_hickman.score(
        run / "results.zip", base / "keys", base / "dump", tmp_path / "out", plan=plan,
        examiner_case=reviewed,
    )  # fmt: skip


def test_the_sample_follows_the_amendments_hash_order_to_the_30th_reviewable_claim() -> None:
    ids = [f"W{n:03d}" for n in range(1, 151)]
    by_hand = sorted(
        ids, key=lambda c: hashlib.sha256(f"v6-examiner-2026-12-15:{c}".encode()).hexdigest()
    )
    even = {c for c in ids if int(c[1:]) % 2 == 0}
    drawn = score_examiner.examiner_sample(ids, even)
    assert drawn.review == [c for c in by_hand if c in even][:30]
    assert drawn.claims == by_hand[: by_hand.index(drawn.review[-1]) + 1]
    assert score_examiner.examiner_sample(ids[::-1], even) == drawn  # the file's order is no part
    assert score_examiner.examiner_sample(ids, even, 40).review[:30] == drawn.review
    few = score_examiner.examiner_sample(ids, set(by_hand[:5]))
    assert few.review == by_hand[:5] and few.claims == by_hand  # too few: every claim is scored
    with pytest.raises(SystemExit, match="no claim has an item"):
        score_examiner.examiner_sample(ids, set())
    with pytest.raises(SystemExit, match="repeated"):
        score_examiner.examiner_sample(["W001", "W001"], {"W001"}, 1)


def test_the_claims_to_review_are_printed_from_the_results_alone(scored, capsys) -> None:
    run, _ = scored
    assert score_examiner.main([str(run / "results.zip")]) == 0
    printed = capsys.readouterr().out.split()
    assert "C01" in printed and set(printed) <= {"C01", "C02", "C03"}


def test_the_accept_everything_bound_is_scored_with_no_reviewed_case(
    scored,
    tmp_path,
    monkeypatch,
) -> None:
    s = _score(scored, tmp_path, None, monkeypatch)
    after = s["after_review"]
    assert after["examiner"] is None
    assert after["accept_everything"]["card"]["claims"] == 3
    assert after["accept_everything"]["review"]["accepted"] > 0
    assert after["accept_everything"]["links_proposed"] == 0
    md = (tmp_path / "out" / "score.md").read_text("utf-8")
    assert "## After a review (plan amendment 2; reported, never a bar)" in md
    assert "Not scored: no reviewed case was given (--examiner-case)." in md
    # nothing about the bars or R1 moves with it
    assert s["r1_card"]["card"]["decided_recall"]["k"] == 0


def test_the_readiness_marks_are_printed_beside_the_bars(scored, tmp_path, monkeypatch) -> None:
    s = _score(scored, tmp_path, None, monkeypatch)
    ready = s["readiness"]
    assert [m["mark"] for m in ready["marks"]] == ["M1", "M2", "M3"]
    # the second reviewer leaves everything but the support undecided
    every, support = s["after_review"]["accept_everything"], ready["support_only"]
    assert 0 < support["review"]["accepted"] <= every["review"]["accepted"]
    assert ready["marks"][2]["result"] == s["r2"]["card"]["decided_recall"]
    drawn = [(c["rate"], c["seed"]) for c in ready["careless"]]
    assert drawn == [(r, n) for r in (0.05, 0.10) for n in (0, 1, 2)]
    assert all(c["review"]["error_rate"] == c["rate"] for c in ready["careless"])
    md = (tmp_path / "out" / "score.md").read_text("utf-8")
    assert "## Readiness marks (plan amendment 7; beside the bars, never one of them)" in md
    # the marks never enter the plan's bars, and no other plan prints them
    assert not any("M1" in str(b) for b in s["bars"])
    assert "readiness" not in _score(scored, tmp_path, None, monkeypatch, plan="v5")


def test_accepting_only_the_support_leaves_a_contradicting_item_undecided(case, tmp_path) -> None:
    from datetime import UTC, datetime

    from eval.simulated_expert import rubber_stamp_review

    with closing(connect(case)) as conn:
        run = last_run(conn)
        items = [
            e for c in run["manifest"].values() for e in load_evidence(conn, c["evidence"])
            if e.stance is not Stance.IRRELEVANT
        ]  # fmt: skip
        conn.execute(
            "UPDATE evidence_items SET stance = 'contradicts' WHERE id = ?", (items[0].id,)
        )
        done = rubber_stamp_review(
            conn, run["manifest"], lambda: datetime.now(UTC), Stance.SUPPORTS
        ).accepted
        accepted = {i for ids in done.values() for i in ids}
        now = {
            e.id: e for c in run["manifest"].values() for e in load_evidence(conn, c["evidence"])
        }
    left = now[items[0].id].status
    assert left is items[0].status is not EvidenceStatus.ACCEPTED and items[0].id not in accepted
    assert accepted == {i for i, e in now.items() if e.stance is Stance.SUPPORTS}


def _after(n: int, supported: int = 0, contradicted: int = 0, missing: int = 0) -> dict:
    return {
        "wrong": {
            "supported": [f"S{i}" for i in range(supported)],
            "contradicted": [f"C{i}" for i in range(contradicted)],
        },
        "card": {"claims": n, "not_predicted": [f"X{i}" for i in range(missing)]},
    }


def _ceiling(k: int, n: int, missing: int = 0) -> dict:
    return {"decided_recall": rate(k, n), "not_predicted": ["X"] * missing}


@pytest.mark.parametrize(
    ("everything", "support", "ceiling", "want"),
    [
        (_after(150), _after(150), _ceiling(70, 99), [True, True, True]),
        (_after(150, 1), _after(150, 0, 1), _ceiling(70, 99), [True, True, True]),
        # one of each is two wrong claims
        (_after(150, 1, 1), _after(150, 2), _ceiling(69, 99), [False, False, False]),
        # 70% on few claims is not enough: the interval's lower end is under 60%
        (_after(150), _after(150), _ceiling(7, 10), [True, True, False]),
        (_after(150), _after(150), _ceiling(0, 0), [True, True, False]),
        # a claim with no verdict can't show that nothing went wrong
        (_after(150, missing=1), _after(150), _ceiling(99, 99, 1), [False, True, False]),
    ],
)
def test_a_mark_passes_only_inside_its_limit(everything, support, ceiling, want) -> None:  # noqa: ANN001
    got = score_examiner.marks(everything, support, ceiling)
    assert [m["pass"] for m in got] == want
    text = "\n".join(score_examiner.mark_lines(got, []))
    assert text.count("| FAIL |") == want.count(False)
    for i in everything["wrong"]["supported"] + support["wrong"]["contradicted"]:
        assert i in text


def test_a_wrong_claim_is_named_by_the_verdict_it_got() -> None:
    gold = [_gold("C1", "supported"), _gold("C2", "unproven"), _gold("C3", "contradicted")]
    got = [_said("C1", "contradicted"), _said("C2", "supported"), _said("C3", "contradicted")]
    assert score_examiner._wrong(gold, got) == {"supported": ["C2"], "contradicted": ["C1"]}


def test_a_run_under_other_rules_is_not_re_decided(scored, tmp_path, monkeypatch) -> None:
    """Else a change of the rules would read as the reviewer's effect (Claude review on #363)."""
    from core.audit import rules

    monkeypatch.setattr(rules, "RULE_VERSION", "99.0.0")
    with pytest.raises(SystemExit, match="score it from the commit it ran on"):
        _score(scored, tmp_path, None, monkeypatch)


def test_a_run_that_used_an_agents_proposal_is_refused(scored, tmp_path, monkeypatch, case) -> None:
    """An examiner's later confirm of such a proposal would move a scored verdict."""
    from core.audit import testability

    monkeypatch.setattr(testability, "accepted_in", lambda conn, run: {"C01": (["a"], "sha")})
    with pytest.raises(SystemExit, match="used an agent's proposal"):
        _score(scored, tmp_path, case, monkeypatch)


def test_a_journal_handed_back_with_the_case_is_scored_and_hashed(
    scored, tmp_path, monkeypatch, case
) -> None:
    """Decisions still in the -wal are read, so the score names that file's hash too."""
    with closing(sqlite3.connect(case)) as held:  # an app left open: nothing is folded back
        held.execute("PRAGMA journal_mode = wal")
        held.execute("SELECT COUNT(*) FROM claims").fetchone()
        assert _review(case, "C01", EvidenceStatus.ACCEPTED, Stance.SUPPORTS)
        wal = case.with_name("case.db-wal")
        sha = hashlib.sha256(wal.read_bytes()).hexdigest()
        e = _score(scored, tmp_path, case, monkeypatch)["after_review"]["examiner"]
        assert hashlib.sha256(wal.read_bytes()).hexdigest() == sha
    assert e["reviewers"] == [EXAMINER]
    assert e["reviewed_journals_sha256"] == {"-wal": sha}
    assert f"its -wal file `{sha}`" in (tmp_path / "out" / "score.md").read_text("utf-8")


def test_other_plans_have_no_examiner_step(scored, tmp_path, monkeypatch, case) -> None:
    assert "after_review" not in _score(scored, tmp_path, None, monkeypatch, plan="v5")
    with pytest.raises(SystemExit, match="--plan v6"):
        _score(scored, tmp_path, case, monkeypatch, plan="v5")


def test_an_examiners_accept_is_scored_by_the_rules(scored, tmp_path, monkeypatch, case) -> None:
    assert _review(case, "C01", EvidenceStatus.ACCEPTED, Stance.SUPPORTS)
    before = case.read_bytes()
    e = _score(scored, tmp_path, case, monkeypatch)["after_review"]["examiner"]
    assert sorted(e["sample"]) == ["C01", "C02", "C03"]
    assert "C01" in e["to_review"]
    assert e["after_review_asked"]["claims"] == len(e["to_review"])
    # the examiner never pressed "re-run the verdicts": the scorer decides again on its copy
    assert e["after_review"]["missed_supported"]["k"] == 0
    assert e["before_review"]["missed_supported"]["k"] == 1
    assert e["after_review"]["false_supported"]["k"] == 0
    assert e["reviewers"] == [EXAMINER]
    assert e["reviewed_sha256"] == hashlib.sha256(before).hexdigest()
    assert e["reviewed_journals_sha256"] == {}
    assert case.read_bytes() == before  # what they handed back is never written to
    assert "C01" not in e["never_reviewed"]
    assert e["overridden"] == e["other_tables_changed"] == []
    assert e["other_actions"] == {}
    md = (tmp_path / "out" / "score.md").read_text("utf-8")
    assert f"Reviewed by: {EXAMINER}." in md and "After the examiner" in md


def test_a_wrong_accept_is_counted_as_a_false_supported(
    scored,
    tmp_path,
    monkeypatch,
    case,
) -> None:
    """The case where the tool shows support for a claim the key does not support."""
    import json

    from tests.test_validation_score import GOLD

    run, _ = scored
    keys = tmp_path / "keys"
    keys.mkdir()
    rows = [dict(g) for g in GOLD]
    rows[0]["gold_verdict"] = "unproven"  # the examiner accepts C01's support all the same
    (keys / "gold.jsonl").write_text("".join(json.dumps(g) + "\n" for g in rows), "utf-8")
    _review(case, "C01", EvidenceStatus.ACCEPTED, Stance.SUPPORTS)
    monkeypatch.setattr(score_examiner.examiner_step, "__defaults__", (3,))
    s = score_hickman.score(
        run / "results.zip", keys, run.parent / "dump", tmp_path / "out", plan="v6",
        examiner_case=case,
    )  # fmt: skip
    e = s["after_review"]["examiner"]
    assert e["after_review"]["false_supported"]["k"] == 1
    assert e["wrong_support_accepted"]["claims"] == ["C01"]
    assert e["wrong_support_accepted"]["n"] >= 1


def test_the_apps_own_rerun_and_an_override_are_read(
    scored,
    tmp_path,
    monkeypatch,
    case,
) -> None:
    _review(case, "C01", EvidenceStatus.ACCEPTED, Stance.SUPPORTS)
    with closing(connect(case)) as conn:
        redecide(conn, EXAMINER)
        actions.override_verdict(conn, "C01", Verdict.UNPROVEN, EXAMINER, "No.")
    e = _score(scored, tmp_path, case, monkeypatch)["after_review"]["examiner"]
    assert e["overridden"] == ["C01"]
    assert e["after_review"]["missed_supported"]["k"] == 0  # the rules' verdict, not the override


def test_a_change_outside_the_review_actions_is_listed(
    scored,
    tmp_path,
    monkeypatch,
    case,
) -> None:
    with closing(connect(case)) as conn:
        actions.add_person(conn, "Someone Else", EXAMINER)
    e = _score(scored, tmp_path, case, monkeypatch)["after_review"]["examiner"]
    assert e["other_tables_changed"] == ["persons"]
    assert e["other_actions"] == {"person.add": 1}


def test_a_withdrawn_stipulation_is_listed_and_moves_no_verdict(
    scored,
    tmp_path,
    monkeypatch,
    case,
) -> None:
    """The rules read stipulations, and the plan gives the examiner none (review on #367)."""
    plain = _score(scored, tmp_path / "a", case, monkeypatch)["after_review"]["examiner"]
    seen = []
    from core.audit import rules

    real = rules.decide_verdict

    def spy(claim, assumptions, evidence, checks, stipulations, *a, **k):  # noqa: ANN001, ANN002, ANN003, ANN202
        seen.append([s.status.value for s in stipulations])
        return real(claim, assumptions, evidence, checks, stipulations, *a, **k)

    with closing(connect(case)) as conn:
        for (sid,) in conn.execute("SELECT id FROM stipulations").fetchall():
            actions.withdraw_stipulation(conn, sid, EXAMINER)
    monkeypatch.setattr(rules, "decide_verdict", spy)
    e = _score(scored, tmp_path / "b", case, monkeypatch)["after_review"]["examiner"]
    assert seen and all(s == ["confirmed"] for s in seen)
    assert e["other_actions"] == {"stipulation.withdraw": 1}
    assert e["other_tables_changed"] == ["stipulations"]
    assert e["after_review"] == plain["after_review"]


@pytest.mark.parametrize("column", ["evidence_id", "reviewer", "decided_at_utc"])
def test_a_decision_moved_to_another_item_or_examiner_is_refused(
    scored,
    tmp_path,
    monkeypatch,
    case,
    column,
) -> None:
    """The log's status and reason still match; the row names something else (review on #367)."""
    _review(case, "C01", EvidenceStatus.ACCEPTED, Stance.SUPPORTS)
    with closing(sqlite3.connect(case)) as conn, conn:
        for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall():
            conn.execute(f'DROP TRIGGER "{name}"')
        row = conn.execute(
            "SELECT id FROM evidence_reviews WHERE reviewer_kind = 'expert'"
        ).fetchone()[0]
        to = {
            "evidence_id": "ev:other",
            "reviewer": "expert:Other",
            "decided_at_utc": "2026-01-01T00:00:00Z",
        }
        conn.execute(f"UPDATE evidence_reviews SET {column} = ? WHERE id = ?", (to[column], row))
    with pytest.raises(SystemExit, match="is not the one it logged"):
        _score(scored, tmp_path, case, monkeypatch)


@pytest.mark.parametrize("how", ["counsel", "removed"])
def test_a_review_that_is_not_the_examiners_is_refused(
    scored,
    tmp_path,
    monkeypatch,
    case,
    how,
) -> None:
    """The audit log ties only an expert's decisions to itself (review on #367)."""
    first = tmp_path / "first.db"
    if how == "removed":  # the run's own case holds an AI review, gone from the returned one
        with closing(connect(case)) as before, closing(sqlite3.connect(":memory:")) as after:
            _counsel_row(before)
            before.backup(after)
            after.execute("DROP TRIGGER IF EXISTS evidence_reviews_no_delete")
            after.execute("DELETE FROM evidence_reviews")
            after.commit()
            monkeypatch.setattr(score_examiner.audit_log, "require_intact", lambda conn: None)
            with pytest.raises(SystemExit, match="changed or removed"):
                score_examiner._same_case(before, after, first.name)
        return
    with closing(connect(case)) as conn:
        _counsel_row(conn)
    with pytest.raises(SystemExit, match="not an examiner's own decision"):
        _score(scored, tmp_path, case, monkeypatch)


def _counsel_row(conn) -> None:  # noqa: ANN001
    with conn:
        item = conn.execute("SELECT id FROM evidence_items ORDER BY id").fetchone()[0]
        conn.execute(
            "INSERT INTO evidence_reviews"
            " (id, evidence_id, seq, reviewer, reviewer_kind, status, reason, decided_at_utc)"
            " VALUES ('rv:c', ?, 9, 'counsel:Someone', 'counsel', 'counsel_accepted', 'made up',"
            " '2026-12-22T00:00:00Z')",
            (item,),
        )


def test_a_decision_written_outside_the_app_is_refused(scored, tmp_path, monkeypatch, case) -> None:
    """The log's start still matches; the stored decision has no entry (Claude review on #363)."""
    with closing(connect(case)) as conn, conn:
        item = conn.execute("SELECT id FROM evidence_items ORDER BY id").fetchone()[0]
        conn.execute(
            "INSERT INTO evidence_reviews"
            " (id, evidence_id, seq, reviewer, reviewer_kind, status, reason, decided_at_utc)"
            " VALUES ('rv:x', ?, 9, ?, 'expert', 'accepted', 'made up', '2026-12-22T00:00:00Z')",
            (item, EXAMINER),
        )
    with pytest.raises(SystemExit, match="added outside Mabillon"):
        _score(scored, tmp_path, case, monkeypatch)


@pytest.mark.parametrize(
    ("sql", "why"),
    [
        ("UPDATE evidence_items SET stance = 'irrelevant'", "evidence_items"),
        ("UPDATE messages SET body = 'other words'", "messages"),
        ("UPDATE check_results SET outcome = 'pass'", "check_results"),
        ("DELETE FROM audit_log WHERE seq = 1", "another build|audit log"),
    ],
)
def test_a_case_that_is_not_that_run_reviewed_is_refused(
    scored,
    tmp_path,
    monkeypatch,
    case,
    sql,
    why,
) -> None:
    with closing(sqlite3.connect(case)) as conn, conn:
        for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall():
            conn.execute(f'DROP TRIGGER "{name}"')
        assert conn.execute(sql).rowcount > 0
    with pytest.raises(SystemExit, match=why):
        _score(scored, tmp_path, case, monkeypatch)
    assert not (tmp_path / "out" / "score.json").exists()


PLANTED = {
    "trigger": """
        CREATE TRIGGER planted AFTER INSERT ON verdicts WHEN NEW.claim_id = 'C01' BEGIN
          UPDATE verdicts SET verdict = 'supported', supported_basis = 'confirmed',
            cited_json = json_object('checks', json('[]'), 'evidence', json_array(
              (SELECT id FROM evidence_items WHERE id LIKE 'ev:asm:C01:%'
               AND stance = 'supports' LIMIT 1)), 'stipulations', json('[]'))
          WHERE id = NEW.id; END;""",
    "view": """
        DROP VIEW evidence_status;
        CREATE VIEW evidence_status AS
          SELECT id AS evidence_id, 'accepted' AS status FROM evidence_items;""",
    "index": "CREATE INDEX planted ON verdicts(verdict);",
    "verdicts": "UPDATE verdicts SET verdict = 'supported', supported_basis = 'confirmed';",
}


@pytest.mark.parametrize("how", PLANTED)
def test_nothing_planted_in_the_returned_file_moves_a_verdict(
    scored, tmp_path, monkeypatch, case, how
) -> None:
    """Only the logged decisions are taken from it, entered again on the run's own case (duet
    review on #367)."""
    plain = _score(scored, tmp_path / "a", case, monkeypatch)["after_review"]["examiner"]
    with closing(sqlite3.connect(case)) as conn:
        conn.executescript(PLANTED[how])
    e = _score(scored, tmp_path / "b", case, monkeypatch)["after_review"]["examiner"]
    assert e["after_review"] == plain["after_review"]
    assert e["after_review"]["missed_supported"]["k"] == 1  # C01, which nobody accepted
    assert e["wrong_support_accepted"] == plain["wrong_support_accepted"]
    assert e["never_reviewed"] == plain["never_reviewed"]


def test_a_changed_mind_is_scored_by_the_last_decision(scored, tmp_path, monkeypatch, case) -> None:
    """Accepted, then dismissed: the decisions are entered again in the order they were made."""
    assert _review(case, "C01", EvidenceStatus.ACCEPTED, Stance.SUPPORTS)
    assert _review(case, "C01", EvidenceStatus.DISMISSED, Stance.SUPPORTS)
    e = _score(scored, tmp_path, case, monkeypatch)["after_review"]["examiner"]
    assert e["after_review"]["missed_supported"]["k"] == 1
    assert "C01" not in e["never_reviewed"]

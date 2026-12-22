"""Validation v6's examiner step (plan amendment 2, eval/validation/score_examiner.py)."""

# ruff: noqa: F811  (the shared `scored` fixture is imported by name)
from __future__ import annotations

import hashlib
import shutil
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from core.contracts import EvidenceStatus, Stance, Verdict
from core.db import connect
from core.pipeline import last_run, load_evidence
from core.review import actions
from core.review.redecide import redecide
from eval.simulated_expert import rubber_stamp_review
from eval.validation import score_examiner, score_hickman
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


def test_the_sample_is_the_amendments_hash_order_and_only_grows() -> None:
    ids = [f"W{n:03d}" for n in range(1, 151)]
    by_hand = sorted(
        ids, key=lambda c: hashlib.sha256(f"v6-examiner-2026-12-15:{c}".encode()).hexdigest()
    )
    assert score_examiner.examiner_sample(ids) == by_hand[:30]
    assert score_examiner.examiner_sample(ids[::-1]) == by_hand[:30]  # the file's order is no part
    assert score_examiner.examiner_sample(ids, 40)[:30] == by_hand[:30]
    with pytest.raises(SystemExit, match="cannot be drawn"):
        score_examiner.examiner_sample(ids[:29])
    with pytest.raises(SystemExit, match="repeated"):
        score_examiner.examiner_sample(["W001", "W001"], 1)


def test_the_accept_everything_bound_is_scored_with_no_reviewed_case(
    scored,
    tmp_path,
    monkeypatch,
) -> None:
    s = _score(scored, tmp_path, None, monkeypatch)
    after = s["after_review"]
    assert after["examiner"] is None
    for way in ("no_links", "all_links"):
        assert after["accept_everything"][way]["card"]["claims"] == 3
        assert after["accept_everything"][way]["review"]["accepted"] > 0
    md = (tmp_path / "out" / "score.md").read_text("utf-8")
    assert "## After a review (plan amendment 2; reported, never a bar)" in md
    assert "Not scored: no reviewed case was given (--examiner-case)." in md
    # nothing about the bars or R1 moves with it
    assert s["r1_card"]["card"]["decided_recall"]["k"] == 0


def test_other_plans_have_no_examiner_step(scored, tmp_path, monkeypatch, case) -> None:
    assert "after_review" not in _score(scored, tmp_path, None, monkeypatch, plan="v5")
    with pytest.raises(SystemExit, match="--plan v6"):
        _score(scored, tmp_path, case, monkeypatch, plan="v5")


def test_an_examiners_accept_is_scored_by_the_rules(scored, tmp_path, monkeypatch, case) -> None:
    assert _review(case, "C01", EvidenceStatus.ACCEPTED, Stance.SUPPORTS)
    before = case.read_bytes()
    e = _score(scored, tmp_path, case, monkeypatch)["after_review"]["examiner"]
    assert sorted(e["sample"]) == ["C01", "C02", "C03"]
    # the examiner never pressed "re-run the verdicts": the scorer decides again on its copy
    assert e["after_review"]["missed_supported"]["k"] == 0
    assert e["before_review"]["missed_supported"]["k"] == 1
    assert e["after_review"]["false_supported"]["k"] == 0
    assert e["reviewers"] == [EXAMINER]
    assert e["reviewed_sha256"] == hashlib.sha256(before).hexdigest()
    assert case.read_bytes() == before  # what they handed back is never written to
    assert "C01" not in e["never_reviewed"]
    assert e["overridden"] == e["other_tables_changed"] == []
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


def test_the_rubber_stamp_confirms_links_only_when_asked(case) -> None:
    other = case.with_name("other.db")
    shutil.copyfile(case, other)
    for path, asked in ((case, False), (other, True)):
        with closing(connect(path)) as conn:
            account = conn.execute("SELECT id FROM accounts ORDER BY id").fetchone()[0]
            who = actions.add_person(conn, "Pat Doe", EXAMINER)
            with conn:
                conn.execute(
                    "INSERT INTO identity_links (id, account_id, person_id, status, tier, basis)"
                    " VALUES ('link:t', ?, ?, 'proposed', 'inferred', 'test')",
                    (account, who),
                )
            now = score_examiner.datetime.now(score_examiner.UTC)
            manifest = last_run(conn)["manifest"]
            done = rubber_stamp_review(conn, manifest, lambda now=now: now, confirm_links=asked)
            status = conn.execute(
                "SELECT status FROM identity_links WHERE id = 'link:t'"
            ).fetchone()[0]
        assert status == ("confirmed" if asked else "proposed")
        assert done.summary().get("links_confirmed") == (1 if asked else None)

"""A decision on a record belongs to the claim as the expert read it (bug hunt of 2026-12-30: an
acceptance for "'tickets' refers to concert tickets" made "'tickets' refers to narcotics" Supported
once the claim was reworded and audited again, with nothing left to review).

Synthetic case01 with the demo's scripted answers; no model. The script answers by claim id, so a
reworded claim gets the same assumptions, records, stances and quotes back: the case in which an
item's id, and with it the old decision, comes back too."""

from __future__ import annotations

import html
import itertools
import json
import re
import shutil
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qsl, quote

import pytest

from core import pipeline
from core.audit.assumption_filler import LocalAssumptionFiller
from core.bundle import export
from core.bundle.verify import FAIL, verify_bundle
from core.casework import cases, cloud, remove
from core.contracts import ClaimStatus, ClaimType, EvidenceStatus, Stance, Verdict
from core.db import connect
from core.report import html as report_html
from core.review import actions, activity, audit_log, reworded
from core.review.redecide import redecide
from core.review.status import SUPPORTED_EXPERT, claim_state, claim_states
from eval import demo
from eval.pipeline_fakes import FAKE_REVIEW_RUN, FAKE_STANCE_RUN, FakeReviewer, PhraseLabeler
from eval.run_pipeline import build_case
from tests.fake_model import FakeModel
from tests.test_assumption_filler import DRAFT
from ui.app import App, Request

EXPERT = "expert:Test Expert"
OTHER = "expert:Dana Reyes"
MEANING = "C17"  # Supported on accepted records, one part of it the meaning of words
AGAINST = "C19"  # Contradicted on accepted records
ASIDE = "C06"  # Unproven, its records dismissed
WAITING = "C05"  # its two supporting records wait for a first decision
NEW = 'On March 11, 2026, PETROV wrote in Russian to "Катя" that he would sell her the car.'


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("demo-reworded")
    demo.reset(root)
    return root


@pytest.fixture
def root(built, tmp_path) -> Path:
    out = tmp_path / "demo"
    shutil.copytree(built, out)
    return out


@pytest.fixture
def conn(root) -> Iterator[sqlite3.Connection]:
    (case,) = cases.list_cases(demo.cases_dir(root))
    c = connect(case.db)
    yield c
    c.close()


def _audit(conn: sqlite3.Connection) -> None:
    pipeline.run_audit(conn, demo._components(conn, demo.load_gold()))


def _reword(conn: sqlite3.Connection, claim_id: str, text: str, who: str = EXPERT) -> str:
    """The claim's words before."""
    (was,) = conn.execute("SELECT text FROM claims WHERE id = ?", (claim_id,)).fetchone()
    actions.set_claim_status(conn, claim_id, ClaimStatus.EDITED, who, text=text)
    return was


def _statuses(conn: sqlite3.Connection, claim_id: str) -> Counter:
    """How the records the rules read stand, by status."""
    st = claim_state(conn, claim_id)
    return Counter(x.status.value for x in st.evidence if x.stance is not Stance.IRRELEVANT)


def _reviews(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM evidence_reviews").fetchone()[0]


def _supporting(conn: sqlite3.Connection, claim_id: str) -> list[str]:
    return [x.id for x in claim_state(conn, claim_id).evidence if x.stance is Stance.SUPPORTS]


# ---------------------------------------------------------------- the audit asks again


@pytest.mark.parametrize(
    "claim_id, was, now",
    [
        (MEANING, {"accepted": 4}, Verdict.UNPROVEN),
        (AGAINST, {"accepted": 5}, None),  # a failed check may still contradict it
        (ASIDE, {"dismissed": 3}, Verdict.UNPROVEN),
    ],
)
def test_no_decision_carries_over_to_a_reworded_claim(conn, claim_id, was, now):
    before = {st.claim.id: (st.label, _statuses(conn, st.claim.id)) for st in claim_states(conn)}
    assert before[claim_id][1] == was
    _reword(conn, claim_id, NEW)
    _audit(conn)
    st = claim_state(conn, claim_id)
    assert not st.stale and set(_statuses(conn, claim_id)) == {"open"}
    assert now is None or st.decision.verdict is now
    assert not st.decision.cited_evidence_ids
    # no other claim is asked again
    after = {st.claim.id: (st.label, _statuses(conn, st.claim.id)) for st in claim_states(conn)}
    assert {c for c in after if after[c] != before[c]} == {claim_id}


def test_the_new_words_are_supported_only_once_an_expert_accepts_for_them(conn):
    old = _reword(conn, MEANING, NEW)
    _audit(conn)
    # asked once: a later audit of the same words keeps what is decided for them
    st = claim_state(conn, MEANING)
    for x in st.evidence:
        if x.stance is Stance.SUPPORTS:
            assert reworded.asked_again(conn, x.id).text == old
            actions.decide_evidence(conn, x.id, EvidenceStatus.ACCEPTED, OTHER, "Read the new one.")
    redecide(conn, OTHER)
    assert claim_state(conn, MEANING).label == SUPPORTED_EXPERT
    n = _reviews(conn)
    _audit(conn)
    assert claim_state(conn, MEANING).label == SUPPORTED_EXPERT and _reviews(conn) == n


def test_a_decision_made_after_the_rewording_stays(conn):
    """The page shows the claim's new words as soon as they are saved, so a decision made before
    the next audit is one on those words."""
    _reword(conn, MEANING, NEW)
    first, *rest = (x for x in claim_state(conn, MEANING).evidence if x.stance is Stance.SUPPORTS)
    actions.decide_evidence(conn, first.id, EvidenceStatus.DISMISSED, OTHER, "Not a sale.")
    _audit(conn)
    now = {x.id: x.status for x in claim_state(conn, MEANING).evidence}
    assert now[first.id] is EvidenceStatus.DISMISSED
    assert reworded.asked_again(conn, first.id) is None
    assert {now[x.id] for x in rest} == {EvidenceStatus.OPEN}


def test_words_put_back_before_the_next_audit_keep_their_decisions(conn):
    before = _statuses(conn, MEANING)
    old = _reword(conn, MEANING, NEW)
    _reword(conn, MEANING, old)
    n = _reviews(conn)
    _audit(conn)
    assert claim_state(conn, MEANING).label == SUPPORTED_EXPERT
    assert _statuses(conn, MEANING) == before and _reviews(conn) == n


def test_words_put_back_after_an_audit_are_asked_about_again(conn):
    old = _reword(conn, MEANING, NEW)
    _audit(conn)
    _reword(conn, MEANING, old)
    _audit(conn)
    assert _statuses(conn, MEANING) == {"open": 4}


def test_a_rerun_after_an_older_versions_audit_asks_again_too(conn, monkeypatch):
    """An audit before pipeline 0.2.3 gave the new words the old acceptance. Running the rules
    again on what it stored must not give it to them a second time."""
    _reword(conn, MEANING, NEW)
    with monkeypatch.context() as m:
        m.setattr(reworded, "ask_again", lambda *a, **k: None)
        _audit(conn)
    assert claim_state(conn, MEANING).label == SUPPORTED_EXPERT
    redecide(conn, EXPERT)
    st = claim_state(conn, MEANING)
    assert st.decision.verdict is Verdict.UNPROVEN and not st.stale
    assert _statuses(conn, MEANING) == {"open": 4}


@pytest.mark.parametrize("status", (ClaimStatus.ACCEPTED, ClaimStatus.REMOVED))
def test_a_claim_accepted_as_written_or_taken_out_and_put_back_keeps_its_decisions(conn, status):
    n = _reviews(conn)
    actions.set_claim_status(conn, MEANING, status, EXPERT)
    actions.set_claim_status(conn, MEANING, ClaimStatus.ACCEPTED, EXPERT)
    (text,) = conn.execute("SELECT text FROM claims WHERE id = ?", (MEANING,)).fetchone()
    actions.set_claim_status(conn, MEANING, ClaimStatus.EDITED, EXPERT, text=text)  # no new word
    _audit(conn)
    assert claim_state(conn, MEANING).label == SUPPORTED_EXPERT and _reviews(conn) == n


def _retype(conn: sqlite3.Connection, claim_id: str, to: ClaimType) -> None:
    """Only a type code changed can be set back (core/claims/safe_type.py), so the entry that
    does it is written here as actions.set_type_back writes it."""
    (was,) = conn.execute("SELECT claim_type FROM claims WHERE id = ?", (claim_id,)).fetchone()
    with conn:
        conn.execute("UPDATE claims SET claim_type = ? WHERE id = ?", (to.value, claim_id))
        p = {"claim_id": claim_id, "claim_type": to.value, "was": was, "words": ""}
        audit_log.append(conn, actions._now(None), EXPERT, "claim.type", p)


def test_a_claim_set_to_another_type_is_asked_about_again(conn):
    """The rules ask other things of another type, and the page names the type beside the words."""
    _retype(conn, MEANING, ClaimType.IDENTITY)
    _audit(conn)
    assert _statuses(conn, MEANING) == {"open": 4}
    again = [reworded.asked_again(conn, i) for i in _supporting(conn, MEANING)]
    assert {(a.reworded, a.text, a.claim_type) for a in again} == {(False, None, "content_meaning")}


def test_an_audited_claims_id_is_never_given_to_other_words(root, conn):
    """A claim taken out keeps its row, and after an audit its document stays too, so no claim can
    be added under its id and take over the decisions made for the old words."""
    (para, source) = conn.execute(
        "SELECT c.paragraph_id, g.source_id FROM claims c JOIN govdoc_paragraphs p"
        " ON p.id = c.paragraph_id JOIN govdocs g ON g.id = p.govdoc_id WHERE c.id = ?",
        (MEANING,),
    ).fetchone()
    actions.set_claim_status(conn, MEANING, ClaimStatus.REMOVED, EXPERT)
    with pytest.raises(sqlite3.IntegrityError):
        actions.add_claim(conn, MEANING, para, NEW, ClaimType.CONTENT_MEANING, EXPERT)
    (case,) = cases.list_cases(demo.cases_dir(root))
    with pytest.raises(actions.ReviewError, match="an audit has run on this case"):
        remove.remove_file(case, conn, source, EXPERT, "Wrong document.")


# ---------------------------------------------------------------- whoever decided


def _decided_by(conn: sqlite3.Connection, kind: str, who: str, status: str) -> list[str]:
    """Every record of WAITING the rules read, decided by someone other than an expert, as the
    schema stores one (no page or command records counsel's acceptance yet)."""
    ids = _supporting(conn, WAITING)
    (model,) = conn.execute("SELECT MIN(id) FROM model_runs").fetchone()
    now = actions._iso(actions._now(None))
    with conn:
        conn.executemany(
            "INSERT INTO evidence_reviews VALUES (?, ?, 1, ?, ?, ?, 'It says so.', ?, NULL, ?)",
            [
                (f"rv:{i}#1", i, kind, who, status, model if kind == "ai" else None, now)
                for i in ids
            ],
        )
    return ids


@pytest.mark.parametrize(
    "kind, who, status",
    [
        ("counsel", "counsel:Ann Lee", "counsel_accepted"),
        ("ai", "ai:local", "ai_accepted"),
        ("ai", "ai:local", "dismissed"),
    ],
)
def test_counsels_and_the_ai_reviewers_decisions_do_not_carry_over_either(conn, kind, who, status):
    ids = _decided_by(conn, kind, who, status)
    _audit(conn)
    assert _statuses(conn, WAITING) == {status: len(ids)}  # the same words: they stand
    _reword(conn, WAITING, 'On March 12, 2026, PETROV told @northstar: "need 2 more by friday".')
    _audit(conn)
    assert _statuses(conn, WAITING) == {"open": len(ids)}
    assert {reworded.asked_again(conn, i).who for i in ids} == {who}


# ---------------------------------------------------------------- the trail


def test_the_log_says_why_and_the_exported_case_verifies(conn, tmp_path):
    _reword(conn, MEANING, NEW, who=OTHER)
    (changed,) = conn.execute(
        "SELECT MAX(seq) FROM audit_log WHERE action = 'claim.status'"
    ).fetchone()
    _audit(conn)
    run = pipeline.last_run(conn)
    rows = conn.execute(
        "SELECT actor, at_utc, json_extract(payload_json, '$.status'),"
        " json_extract(payload_json, '$.reason'), json_extract(payload_json, '$.claim_changed'),"
        " seq FROM audit_log WHERE action = 'evidence.decide' AND seq > ?",
        (changed,),
    ).fetchall()
    # by whoever reworded the claim, naming that entry, and before the claim's own entry
    assert {tuple(r[:5]) for r in rows} == {
        (OTHER, run["started_at_utc"], "open", reworded.REASONS["words"], changed)
    }
    (closed,) = conn.execute(
        "SELECT seq FROM audit_log WHERE action = ?"
        " AND json_extract(payload_json, '$.claim_id') = ?"
        " AND json_extract(payload_json, '$.run_id') = ?",
        (pipeline.CLAIM_ACTION, MEANING, run["run_id"]),
    ).fetchone()
    assert len(rows) == 4
    assert max(r[5] for r in rows) < closed
    assert audit_log.verify_chain(conn) and audit_log.decision_problem(conn) is None
    # nothing reads as decided after the audit
    assert not any(st.stale for st in claim_states(conn))
    for scope in ("all", None):  # every record, then only what the claims rest on
        path = export.export_bundle(
            conn, tmp_path / f"{scope}.zip", EXPERT, counsel_confirmed=True, include=scope
        ).path
        fails = [f"{f.check}: {f.detail}" for f in verify_bundle(path) if f.level == FAIL]
        assert fails == [], scope


def test_asking_again_is_no_act_of_the_expert_who_reworded_the_claim(conn):
    """The row names that expert, since a review row has to name someone; the trail of what each
    person did, the report's table and the counts of decisions must not."""
    _reword(conn, MEANING, NEW, who=OTHER)
    did = [s for s in activity.steps(conn) if s.actor == OTHER]
    assert [s.action for s in did] == ["claim.status"]
    _audit(conn)
    assert [s for s in activity.steps(conn) if s.actor == OTHER] == did


# ---------------------------------------------------------------- what the pages and report say


HOST = {"host": "127.0.0.1:8765"}


def _app(root: Path) -> App:
    app = App(home=demo.cases_dir(root), port=8765, expert="Test Expert", model_check=None)
    (case,) = cases.list_cases(demo.cases_dir(root))
    app.open_case(case)
    return app


def _words(page: str) -> str:
    said = " ".join(html.unescape(re.sub(r"<[^>]*>", " ", page)).split())
    return re.sub(r"(?<=“) | (?=[”.,:;])", "", said)  # the tags around a quotation


def _page(app: App, path: str) -> str:
    at, _, query = path.partition("?")
    r = app.handle(Request("GET", at, dict(parse_qsl(query)), dict(HOST)))
    assert r.status == 200, (path, r.status)
    return _words(r.body.decode().split("<main", 1)[1])


def _report(conn: sqlite3.Connection) -> str:
    return _words(report_html.render_report(conn).split("<body>", 1)[1])


def test_the_pages_say_why_the_record_is_asked_about_again(root, conn):
    old = _reword(conn, MEANING, NEW, who=OTHER)
    _audit(conn)
    first = _supporting(conn, MEANING)[0]
    was = reworded.asked_again(conn, first)
    who = was.who.removeprefix("expert:")
    app = _app(root)
    claim = _page(app, f"/claim?id={MEANING}")
    assert (
        f"Asked again, because the claim was reworded after {who} accepted this: "
        f"“{was.reason}” The claim read then: “{old}”"
    ) in claim
    assert "Accept Dismiss Reopen" not in claim  # it is open already
    record = _page(app, f"/evidence?id={quote(first)}")
    assert "Asked again The claim was reworded after this was decided." in record
    assert f"Accepted by {who}: “{was.reason}”" in record
    assert f"The claim read then: “{old}”" in record
    log = _page(app, "/log")
    assert f"Asked again about 2 records on {MEANING}, in 4 decisions." in log
    # the fixed reason is Mabillon's: nowhere is it quoted as what a person said
    for said in (claim, record, log):
        assert "Reopened" not in said and f"“{reworded.REASONS['words']}”" not in said


def test_a_page_that_says_decisions_are_kept_says_where(root, conn):
    """Each asks for a full audit. In it the claim just reworded loses its two acceptances, and
    three claims lose what was accepted about a phone's former user."""
    _reword(conn, MEANING, NEW)
    actions.stipulate_device_owner(conn, "dev:item1", "Ivan Petrov", EXPERT)
    actions.add_person(conn, "ALEXANDER SOKOLOV", EXPERT)  # People and accounts asks for one too
    cloud.set_cloud(conn, EXPERT, allowed=False, csam=False)  # Set up draws its last step then
    app = _app(root)
    for path in ("/setup", "/setup?open=run", "/identities", "/claim/new", "/request-letter"):
        said = re.findall(r"[^.:;]*decisions[^.:;]* kept[^.:;]*", _page(app, path))
        where = (
            " kept where the claim is unchanged and the audit asks the same question about the "
            "same record and gets the same answer"
        )
        assert said and all(x.endswith(where) for x in said), (path, said)


class _Hesitates(PhraseLabeler):
    """Another AI, which reads the same words of the same record otherwise."""

    def label(self, assumption, candidate):  # noqa: ANN001, ANN202
        x = super().label(assumption, candidate)
        said = Stance.COMPLICATES if x.stance is Stance.SUPPORTS else x.stance
        return x.model_copy(update={"stance": said})


def test_a_decision_is_kept_where_claim_question_record_and_answer_are_the_same(tmp_path):
    """What those pages say, on a claim read by the app's own filler (its answer is canned)."""
    words = "dont text me about it, use telegram"
    blank = {"people": ["PETROV"], "quoted_text": words, "accounts": [], "handles": []}
    blank |= {"phones": [], "channels": [], "count": None, "duration": None, "window": None}
    day = {"as_written": "On March 19, 2026", "zone": "phone"}
    day |= {"start": "2026-03-19T00:00", "end": "2026-03-20T00:00"}
    rows = [blank | {"template_id": "sender"}]
    rows.append(blank | {"template_id": "record_time", "window": day})
    c = build_case("case01", tmp_path / "case.db")
    nth = itertools.count(1)

    def audit(labeler: PhraseLabeler) -> dict[str, set[str]]:
        """By part of the claim, how the records the AI did not set aside stand."""
        fills = FAKE_STANCE_RUN.model_copy(update={"id": f"run:fill:{next(nth)}"})
        model = FakeModel(json.dumps({"assumptions": rows}), run_id=fills.id)
        comps = pipeline.real_components(
            c,
            replace={"labeler": labeler, "reviewer": FakeReviewer(False)},
            filler=LocalAssumptionFiller(model, c, template=DRAFT),
        )
        comps.reviewable = lambda item: False
        comps.model_runs = (*comps.model_runs, fills, FAKE_STANCE_RUN, FAKE_REVIEW_RUN)
        pipeline.run_audit(c, comps, claim_ids=["C12"])
        st, out = claim_state(c, "C12"), defaultdict(set)
        part = {a.id: a.template_id for a in st.assumptions}
        for x in st.evidence:
            if x.stance is not Stance.IRRELEVANT:
                out[part[x.assumption_id]].add(x.status.value)
        return dict(out)

    def zone(name: str) -> None:
        for phone in ("dev:item1", "dev:item2"):
            actions.set_device_zone(c, phone, name, EXPERT)

    with c:
        c.execute("UPDATE devices SET timezone = NULL")  # the files give none
    zone("America/New_York")
    assert audit(PhraseLabeler()) == {"sender": {"open"}, "record_time": {"open"}}
    for x in _supporting(c, "C12"):
        actions.decide_evidence(c, x, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
    kept = {"sender": {"accepted"}, "record_time": {"accepted"}}
    assert audit(PhraseLabeler()) == kept
    # March 19 is another span of time on a phone set to Chicago
    zone("America/Chicago")
    assert audit(PhraseLabeler()) == kept | {"record_time": {"open"}}
    zone("America/New_York")
    assert audit(PhraseLabeler()) == kept
    assert audit(_Hesitates()) == {"sender": {"open"}, "record_time": {"open"}}
    assert audit(PhraseLabeler()) == kept
    # the claim without its full stop: the same questions, records and answers
    (said,) = c.execute("SELECT text FROM claims WHERE id = 'C12'").fetchone()
    _reword(c, "C12", said.removesuffix("."))
    assert audit(PhraseLabeler()) == {"sender": {"open"}, "record_time": {"open"}}
    c.close()


def test_the_report_says_it_too_and_never_as_a_decision(conn):
    _reword(conn, MEANING, NEW, who=OTHER)
    _audit(conn)
    said = _report(conn)
    who = reworded.asked_again(conn, _supporting(conn, MEANING)[0]).who
    assert f"Not reviewed: the claim was reworded after {who} accepted this item." in said
    # the log's own entries, printed whole at the end, are the one place that holds its reason
    assert "Reopened" not in said and said.count(reworded.REASONS["words"]) == 4
    assert "decisions were made after this run" not in said


def test_the_report_page_counts_only_what_people_decided(root, conn):
    made = re.search(r"The \d+ decisions on records .*?\) 1\.", _page(_app(root), "/report"))
    _reword(conn, MEANING, NEW, who=OTHER)
    _audit(conn)
    assert made and made[0] in _page(_app(root), "/report")


def test_a_changed_type_is_said_with_the_type_it_was(root, conn):
    _retype(conn, MEANING, ClaimType.IDENTITY)
    _audit(conn)
    was = reworded.asked_again(conn, _supporting(conn, MEANING)[0])
    assert (
        "Asked again, because the claim's type was changed after "
        f"{was.who.removeprefix('expert:')} accepted this: “{was.reason}” It was listed as content"
        " meaning then."
    ) in _page(_app(root), f"/claim?id={MEANING}")
    assert f"the claim's type was changed after {was.who} accepted" in _report(conn)


@pytest.mark.parametrize(
    "kind, who, status, claim, report",
    [
        (
            "counsel",
            "counsel:Ann Lee",
            "counsel_accepted",
            "after counsel Ann Lee, not an expert, accepted this: “It says so.”",
            "after counsel:Ann Lee (counsel's work product, not an expert) accepted this item.",
        ),
        (
            "ai",
            "ai:local",
            "dismissed",
            "after the AI reviewer dismissed this. The claim read then:",
            "after the local AI reviewer dismissed this item.",
        ),
    ],
)
def test_an_earlier_decision_that_was_no_experts_never_reads_as_one(
    root, conn, kind, who, status, claim, report
):
    _decided_by(conn, kind, who, status)
    _reword(conn, WAITING, 'On March 12, 2026, PETROV told @northstar: "need 2 more by friday".')
    _audit(conn)
    assert claim in _page(_app(root), f"/claim?id={WAITING}")
    assert report in _report(conn)

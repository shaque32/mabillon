"""What the pages, the report and the log say about the AI's answers.

An "irrelevant" answer with no quote is a valid answer (the signed prompt allows it), so it is
counted as one, apart from the answers Mabillon could not use. A claim names the records the AI
gave no usable answer about. A quote is checked by the script it is written in. No page calls the
AI reviewer local: in a case on cloud AI it is not.
"""

from __future__ import annotations

import html
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

import eval.run_pipeline as rp
from core import pipeline
from core.audit import quotes, stance
from core.audit.assumptions import Proposal, local_window
from core.bundle import export
from core.bundle.verify import FAIL, verify_bundle
from core.contracts import ClaimStatus
from core.llm.runtime import FakeModel
from core.report.html import render_report
from core.review import redecide, status
from core.review.actions import set_claim_status
from eval.fidelity import trace_citations as tc
from tests.test_fidelity_reader import HOST, ZONES
from ui import run_page
from ui.app import App, Request
from ui.pages import Page, _no_answer_block, claim_page

ROOT = Path(__file__).resolve().parent.parent
EXAMINER = "expert:Dana Reyes"
PETROV, REYES = "person:dev:item1:owner", "person:dev:item2:owner"
BODY = "dont text me about it, use telegram"
IRRELEVANT = json.dumps({"stance": "irrelevant", "quote": "", "rationale": "Another message."})


def _words(page: str) -> str:
    page = re.sub(r"<style.*?</style>", "", page, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def _record(prompt: str) -> str:
    return re.search(r"\[RECORD START\]\n(.*?)\n\[RECORD END\]", prompt, re.S).group(1)


def _audited(tmp_path: Path, answer):
    """Synthetic case01 with one claim audited by the real stance labeler on a scripted model."""
    conn = rp.build_case("case01", tmp_path / "case01.db")
    text = f'On March 19, 2026, PETROV texted REYES: "{BODY}".'
    set_claim_status(conn, "C12", ClaimStatus.EDITED, EXAMINER, text=text)
    window = local_window(
        datetime(2026, 3, 19), datetime(2026, 3, 20), "America/New_York", "On March 19, 2026"
    )
    rows = [
        Proposal("sender", {"quoted_text": BODY, "person_ids": [PETROV]}),
        Proposal(
            "record_time", {"quoted_text": BODY, "person_ids": [PETROV, REYES], "window": window}
        ),
    ]
    labeler = stance.create(conn, model=FakeModel(respond=answer))
    comps = pipeline.real_components(conn, replace={"labeler": labeler}, filler=lambda _c, _a: rows)
    return conn, pipeline.run_audit(conn, comps, claim_ids=["C12"])


def _ids(conn) -> set[str]:
    return {i for (i,) in conn.execute("SELECT id FROM messages WHERE body = ?", (BODY,))}


def _outcomes(conn) -> dict[str, int]:
    return dict(conn.execute("SELECT outcome, COUNT(*) FROM model_calls GROUP BY outcome"))


@pytest.fixture(scope="module")
def all_irrelevant(tmp_path_factory):
    conn, result = _audited(tmp_path_factory.mktemp("irrelevant"), lambda _p: IRRELEVANT)
    yield conn, result
    conn.close()


@pytest.fixture(scope="module")
def one_unanswered(tmp_path_factory):
    """No usable answer about the very message the claim quotes; every other one is irrelevant."""
    conn, result = _audited(
        tmp_path_factory.mktemp("unanswered"),
        lambda p: "I cannot help with that." if _record(p) == BODY else IRRELEVANT,
    )
    yield conn, result
    conn.close()


# ---- an "irrelevant" answer with no quote


def test_an_irrelevant_answer_with_no_quote_is_no_failure(all_irrelevant):
    conn, result = all_irrelevant
    asked = sum(_outcomes(conn).values())
    assert asked > 10
    assert _outcomes(conn) == {"ok": asked}
    assert (result.irrelevant_labels, result.dropped_labels, result.stored_items) == (asked, 0, 0)
    assert result.no_answer == {}


def test_the_audit_page_and_the_report_count_it_as_irrelevant(all_irrelevant):
    conn, result = all_irrelevant
    n = result.irrelevant_labels
    page = _words(run_page.run_page(conn, Page("t", "T")))
    assert "no usable answer" not in page and "not usable" not in page
    assert (
        f"For {n} of the {n} questions put to the AI, it called the record irrelevant to the part "
        "of the claim asked about." in page
    )
    report = _words(render_report(conn))
    assert f"{n} answers called a record irrelevant; 0 labels discarded;" in report
    assert "No relevant evidence items were stored for this claim." in report
    assert "No relevant evidence items." in _words(claim_page(conn, Page("t", "T"), "C12"))


def test_an_irrelevant_answer_quoting_a_message_with_no_words_is_no_failure(tmp_path):
    emoji = json.dumps({"stance": "irrelevant", "quote": "\U0001f44d", "rationale": "No words."})
    conn, result = _audited(tmp_path, lambda _p: emoji)
    assert set(_outcomes(conn)) == {"ok"} and result.dropped_labels == 0
    conn.close()


def test_an_irrelevant_answer_with_a_made_up_quote_is_a_failure(tmp_path):
    bad = json.dumps({"stance": "irrelevant", "quote": "zzz never said", "rationale": "No."})
    conn, result = _audited(tmp_path, lambda _p: bad)
    assert result.irrelevant_labels == 0
    assert result.dropped_labels == sum(_outcomes(conn).values())
    assert set(_outcomes(conn)) == {"quote_failed"}
    conn.close()


def test_an_older_audit_is_not_said_to_have_failed(tmp_path):
    """Its log holds one number for both kinds, so the page and the report say both."""
    conn, result = _audited(tmp_path, lambda _p: IRRELEVANT)
    n = result.irrelevant_labels
    conn.execute("DROP TRIGGER IF EXISTS audit_log_no_update")
    for seq, payload in conn.execute("SELECT seq, payload_json FROM audit_log").fetchall():
        p = json.loads(payload)
        if "irrelevant_labels" in p:
            p["dropped_labels"] += p.pop("irrelevant_labels")
            p.pop("no_answer")
            conn.execute(
                "UPDATE audit_log SET payload_json = ? WHERE seq = ?", (json.dumps(p), seq)
            )
    page = _words(run_page.run_page(conn, Page("t", "T")))
    assert "no usable answer" not in page and "not usable" not in page
    assert (
        f"{n} of the AI's {n} answers were not kept. Each called the record irrelevant or failed "
        f"Mabillon's checks: {n} for C12." in page
    )
    assert f"{n} labels not kept (irrelevant, or failed a check);" in _words(render_report(conn))
    conn.close()


# ---- the records the AI gave no usable answer about


def test_a_claim_names_the_records_with_no_usable_answer(one_unanswered):
    conn, result = one_unanswered
    want = _ids(conn)
    assert set(result.no_answer["C12"]) == want and len(want) == 2
    assert result.dropped_labels == _outcomes(conn)["invalid_output"]
    line = status.no_answer_line(2)
    page = claim_page(conn, Page("t", "T"), "C12")
    assert line in _words(page)
    assert "No relevant evidence items" not in _words(page)
    said = html.unescape(page.split(html.escape(line), 1)[1].split("</ul>", 1)[0])
    assert said.count("<li>") == 2 and BODY in said
    report = _words(render_report(conn))
    told = report.split(line, 1)[1][:900]
    assert all(i in told for i in want)
    assert "No relevant evidence items" not in report
    run = _words(run_page.run_page(conn, Page("t", "T")))
    asked = sum(_outcomes(conn).values())
    n = result.dropped_labels
    assert (
        f"{n} of the {asked} questions put to the AI got no usable answer. Each answer was missing "
        f"or failed Mabillon's checks: {n} for C12. The claim's page names the records." in run
    )


def test_the_audit_page_counts_only_the_questions_that_were_asked(one_unanswered):
    """Of an audit that stopped inside a claim, the questions still to come are no part of it, and
    those the challenge step asked are."""
    conn, result = one_unanswered
    asked = sum(_outcomes(conn).values())
    assert result.questions_asked == asked
    conn.execute(
        "UPDATE run_claims SET candidates_total = candidates_total + 7,"
        " candidates_labeled = candidates_labeled + 7"
    )
    page = _words(run_page.run_page(conn, Page("t", "T")))
    conn.rollback()
    assert f"of the {asked} questions put to the AI" in page


def test_the_audit_page_says_where_a_long_list_is_whole(one_unanswered, monkeypatch):
    conn, _result = one_unanswered
    monkeypatch.setattr(run_page, "NO_ANSWER_SHOWN", 1)
    page = _words(run_page.run_page(conn, Page("t", "T")))
    assert "A claim's page names the first 1 of its records; the audit log names all of them." in (
        page
    )


def test_a_record_with_no_text_says_so(one_unanswered):
    conn, _result = one_unanswered
    (empty,) = conn.execute("SELECT id FROM messages WHERE TRIM(body) = '' LIMIT 1").fetchone()
    st = status.claim_state(conn, "C12")
    st.no_answer = [empty]
    block = _no_answer_block(conn, st)
    assert "<li><span class='muted'>(no text)</span> · " in block


def test_a_rules_only_run_keeps_the_names(one_unanswered):
    conn, result = one_unanswered
    redecide.redecide(conn, requested_by=EXAMINER)
    run = pipeline.view_run(conn)
    assert run["mode"] == redecide.MODE
    assert run["no_answer"]["C12"] == result.no_answer["C12"]
    assert status.no_answer_line(2) in _words(claim_page(conn, Page("t", "T"), "C12"))


def test_a_long_list_is_cut_and_says_so():
    ids = [f"msg:{n}" for n in range(status.NO_ANSWER_SHOWN + 3)]
    st = status.ClaimState.__new__(status.ClaimState)
    st.no_answer = ids
    assert st.no_answer_shown == (ids[: status.NO_ANSWER_SHOWN], 3)


# ---- one record read against two parts of a claim is one record


@pytest.mark.parametrize(
    ("way", "said"),
    [
        ("supports", "Mabillon found 1 record it reads as support."),
        ("contradicts", "Mabillon found 1 record(s) it reads as contradicting a core assumption."),
    ],
)
def test_a_record_read_for_two_parts_is_counted_once(tmp_path, way, said):
    def answer(prompt: str) -> str:
        if _record(prompt) != BODY:
            return IRRELEVANT
        return json.dumps({"stance": way, "quote": BODY, "rationale": "The same words."})

    conn, _result = _audited(tmp_path, answer)
    st = status.claim_state(conn, "C12")
    records = {x.record_id for x in st.evidence}
    waiting = st.open_support + st.open_contradicts
    assert waiting > len(records) >= 1  # more items than records
    told = said.replace("1 record", f"{len(records)} record{'' if len(records) == 1 else 's'}")
    told = told.replace("records(s)", "record(s)")
    page = _words(claim_page(conn, Page("t", "T"), "C12"))
    assert told in page or told in " ".join(w for _, w in st.needs())
    if way == "contradicts":  # the report counts the items that support, and calls them items
        assert told in _words(render_report(conn))
    conn.close()


# ---- a quote in a script written without spaces


@pytest.mark.parametrize(
    ("quote", "text", "ok"),
    [
        ("明天去拿钱", "我明天去拿钱", True),
        ("明天去", "我明天去拿钱", True),
        ("お金を持って", "明日お金を持って来て", True),
        ("เอาเงินมา", "พรุ่งนี้เอาเงินมาให้ฉัน", True),
        ("手机", "买iPhone手机吧", True),
        ("3点见", "明天3点见", True),
        # a number is never cut, written in digits or in words
        ("5元", "一共15元", False),
        ("给你5", "给你500元", False),
        ("给你5", "给你5万元", False),
        ("五百", "五百万", False),
        ("十五", "三十五个", False),
        # nor a letter from the mark that belongs to it
        ("ที", "ที่นี่", False),
        # words with spaces between them keep their rule
        ("package", "two packages", False),
        ("its done", "bits done", False),
        ("내일", "내일은 안돼", False),
        ("Phone", "买iPhone手机吧", False),
    ],
)
def test_a_quote_is_cut_at_a_word_by_its_script(quote, text, ok):
    assert quotes.verify_quote(quote, text) is ok


# ---- where the AI reviewer runs


def test_no_page_calls_the_ai_reviewer_local():
    for folder in ("core/report", "core/bundle", "core/review", "ui"):
        for path in (ROOT / folder).rglob("*.py"):
            text = re.sub(r'"\s*\n\s*f?"', "", path.read_text(encoding="utf-8"))
            assert not re.search(r"local AI reviewer", text, re.I), path


def test_a_bundle_holds_the_records_the_report_names(one_unanswered):
    conn, result = one_unanswered
    kept = export.plan(conn, pipeline.view_run(conn), ()).keep["messages"]
    held = {i for r, i in conn.execute("SELECT rowid, id FROM messages") if r in kept}
    assert set(result.no_answer["C12"]) <= held
    conn.execute("DELETE FROM check_results")  # nothing else cites them now
    kept = export.plan(conn, pipeline.view_run(conn), ()).keep["messages"]
    held = {i for r, i in conn.execute("SELECT rowid, id FROM messages") if r in kept}
    conn.rollback()
    assert held == set(result.no_answer["C12"])


def test_a_bundle_of_such_a_case_verifies(one_unanswered, tmp_path):
    conn, _result = one_unanswered
    out = tmp_path / "bundle.zip"
    export.export_bundle(conn, out, EXAMINER, counsel_confirmed=True)
    assert not [f for f in verify_bundle(out) if f.level == FAIL]


# ---- the citation tracer reads the new lines, and a changed one is a fault


@pytest.fixture(scope="module")
def traced(tmp_path_factory):
    folder = tmp_path_factory.mktemp("traced")
    conn, _result = _audited(
        folder, lambda p: "I cannot help with that." if _record(p) == BODY else IRRELEVANT
    )
    conn.commit()
    conn.close()
    db = folder / "case01.db"
    app = App(str(db), expert="Dana Reyes", port=8765)

    def get(path: str, **query: str) -> str:
        return app.handle(Request("GET", path, dict(query), dict(HOST))).text

    pages = {"report": get("/report/read"), "claim": get("/claim", id="C12")}
    reader = tc.page_reader(db, ZONES)
    assert reader is not None

    def excel_place(f) -> str:  # the tracer reads public phones: an Excel row is this case's
        sheet, row = f.locator.split("!")
        return f"«{reader.facts.file(f.source)}», {sheet} sheet, Excel row {row}"

    reader.facts.place = excel_place
    return reader, pages, db


OURS = re.compile(r"usable answer|irrelevant|yourself|no_answer|its conversation|AI reviewer")
BUILD = re.compile(r"Mabillon (?:0\.0\.1, commit \w+(?:, with [a-z ]+)?|\([^)]*\)),")


def _faults(case, kind: str, page: str) -> Counter:
    found = case[0].read(kind, f"{kind}.html", page, "C12" if kind == "claim" else None)
    return Counter((f.kind, f.shown, f.should) for f in found)


@pytest.mark.parametrize("kind", ["claim", "report"])
def test_the_tracer_reads_the_new_lines(traced, kind):
    page = traced[1][kind]
    left = [f for f in _faults(traced, kind, page) if OURS.search(f[1] + f[2])]
    # the run line names this checkout's build, which a tracer of public phones does not know
    assert not [f for f in left if BUILD.sub("", f[1]) != BUILD.sub("", f[2])]


@pytest.mark.parametrize(
    ("kind", "old", "new"),
    [
        ("claim", "no usable answer", "a usable answer"),
        ("claim", "about 2 records", "about 3 records"),
        ("claim", "class='no-answer'", "class='other'"),
        ("claim", "Read them yourself", "Ignore them"),
        ("report", "no usable answer", "a usable answer"),
        ("report", "about 2 records", "about 3 records"),
        ("report", "answers called a record irrelevant", "answers failed"),
        ("report", "Accepted by the AI reviewer.", "Accepted by the local AI reviewer."),
    ],
)
def test_other_words_are_a_fault(traced, kind, old, new):
    page = traced[1][kind]
    assert old in page
    assert _faults(traced, kind, page.replace(old, new, 1)) - _faults(traced, kind, page)

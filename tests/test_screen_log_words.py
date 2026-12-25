"""The Case page's Record line, the Audit log and Activity in reading words, and the Set up
page's claims table folded after an audit (ui/log_words.py, ui/records.py, ui/pages.py). Each
says less in view, and everything it said before is still on the same page: the stored log
entry, action id and time in full, in the row's fold; the run and version rows in the Record
fold; the claims table in its fold. Nothing here is stored, hashed or exported. Synthetic demo
case only."""

from __future__ import annotations

import html
import json
import re
from datetime import UTC, datetime, timedelta

import pytest

from core import pipeline
from core.audit.invariants import check_report_text
from core.casework import cases
from core.db import connect
from core.ingest import tested
from core.report import fmt
from core.report.fmt import e, q
from eval import demo
from tests.test_read_more_setup import at_work, drawn, having, in_view, opened, step_row
from ui import log_words, parts, records
from ui.app import App, Request

PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> App:
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    a = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    a.open_case(case)
    a.case_db = case.db  # type: ignore[attr-defined]
    return a


@pytest.fixture()
def conn(app):  # noqa: ANN201
    c = connect(app.case_db)
    yield c
    c.close()


def _get(app: App, path: str, **query: str) -> str:
    return app.handle(Request("GET", path, query, dict(HOST))).body.decode()


def _text(markup: str) -> str:
    """HTML as the reader sees it: tags off, entities read."""
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


# ---------------------------------------------------------------- names and times


def test_a_stored_time_reads_to_the_second_and_keeps_the_stored_value() -> None:
    stored = "2026-11-25T09:29:01.123456Z"
    said = records.stamp(stored)
    assert _text(said) == "Nov 25, 2026, 9:29:01 AM UTC"
    assert f"title='{stored}'" in said
    assert _text(records.stamp("2026-11-25T21:05:00Z")) == "Nov 25, 2026, 9:05:00 PM UTC"
    assert _text(records.stamp("2026-11-25T00:00:09Z")) == "Nov 25, 2026, 12:00:09 AM UTC"
    # not a time: printed as stored, escaped
    assert records.stamp("soon <b>") == "soon &lt;b&gt;"
    assert records.stamp(None) == ""


def test_only_an_expert_is_named_by_name_alone() -> None:
    assert records.by("expert:Dana Reyes") == "Dana Reyes"
    for other in ("counsel:Dana Reyes", "system", "viewer", "ai_reviewer:test"):
        assert records.by(other) == other  # counsel never reads as an expert
    assert records.by(None) == ""


# ---------------------------------------------------------------- sentences


@pytest.mark.parametrize(
    ("action", "payload", "words"),
    [
        ("case.create", {"name": "Case A"}, "Created the case Case A."),
        ("case.import", {"original_name": "item1.xlsx"}, "Added the file item1.xlsx to the case."),
        (
            "import",
            {"file_name": "item1.xlsx", "counts": {"messages": 1031, "calls": 1, "contacts": 8}},
            "Read item1.xlsx: 1031 messages, 1 call, 8 contacts.",
        ),
        ("import", {"source_id": "item1"}, "Read item1."),
        (
            "import.rows",
            {
                "source_id": "item1",
                "tables": {
                    "sources": {"columns": ["id"], "rows": 1, "sha256": "ab"},
                    "messages": {"columns": ["id"], "rows": 1031, "sha256": "cd"},
                    "calls": {"columns": ["id"], "rows": 0, "sha256": "ef"},
                },
            },
            "Logged hashes of the rows stored from item1: 1032 rows in 2 tables.",
        ),
        ("import.rows", {"source_id": "item1"}, "Logged hashes of the rows stored from item1."),
        ("claim.add", {"claim_id": "C01"}, "Added claim C01."),
        (
            "claim.status",
            {"claim_id": "C02", "was": "proposed", "status": "accepted"},
            "Changed claim C02 from proposed to accepted.",
        ),
        (
            "pipeline.claim",
            {"claim_id": "C01", "done": 1, "total": 23},
            "Audited claim C01 (1 of 23).",
        ),
        (
            "pipeline.run",
            {"mode": "rules_only"},
            "Re-ran the verdict rules on the stored evidence. No model ran.",
        ),
        ("pipeline.run", {}, "Ran an audit. This entry's time is when it started."),
        (
            "pipeline.run",
            {"finished_at_utc": "2026-11-25T09:31:07.5Z"},
            "Ran an audit: started at this entry's time, finished Nov 25, 2026, 9:31:07 AM UTC.",
        ),
        (
            "import.format",
            {"source_id": "item1", "format": "Cellebrite Excel export", "tested": False},
            "Checked the export format of item1: Cellebrite Excel export, not tested with "
            "Mabillon.",
        ),
        # an older entry with no notice never says "tested" in this screen's words
        (
            "import.format",
            {
                "source_id": "s1",
                "format": "Cellebrite UFDR",
                "stated_version": "7.48",
                "tested": True,
            },
            "Checked the export format of s1: Cellebrite UFDR 7.48.",
        ),
        (
            "pipeline.claim",
            {"claim_id": "D03", "done": 23, "total": 23, "not_tested": "Not tested: because."},
            "Audited claim D03 (23 of 23). Nothing was checked for it. The full entry says why.",
        ),
        (
            "pipeline.claim",
            {"claim_id": "C04", "done": 4, "total": 23, "unlabeled": "Evidence was not sent."},
            "Audited claim C04 (4 of 23). Its evidence was not labeled. The full entry says why.",
        ),
        (
            "pipeline.claim",
            {"claim_id": "C01", "done": 1, "total": 23, "unlabeled": None, "not_tested": None},
            "Audited claim C01 (1 of 23).",
        ),
        # an entry that does not say whether the format was tested says neither
        (
            "import.format",
            {"source_id": "item1", "format": "Cellebrite Excel export"},
            "Checked the export format of item1: Cellebrite Excel export.",
        ),
        (
            "flag.add",
            {"kind": "wrong_label", "claim_id": "C01"},
            "Flagged a label as wrong on claim C01.",
        ),
        (
            "flag.add",
            {"kind": "missed_record", "claim_id": "C01"},
            "Flagged a record as missed on claim C01.",
        ),
        (
            "flag.add",
            {"kind": "verdict", "claim_id": "C01"},
            "Flagged disagreement with the verdict on claim C01.",
        ),
        ("flag.add", {"claim_id": "C01"}, "Flagged a label or verdict on claim C01."),
        (
            "challenge.query",
            {"claim_id": "C03", "kind": "window", "total": 1, "searched": "Searched a window."},
            "Ran the counter-search for claim C03: 1 record found.",
        ),
        # nothing found is said with what was searched
        (
            "challenge.query",
            {
                "claim_id": "C03",
                "kind": "other_app",
                "total": 0,
                "searched": "Searched messages on \x02item1\x03, on every app it does not name.",
            },
            "Ran the counter-search for claim C03: 0 records found. Searched messages on "
            "item1, on every app it does not name.",
        ),
        (
            "claim.status",
            {"claim_id": "C02", "was": "edited", "status": "edited", "text": "b", "was_text": "a"},
            "Reworded claim C02.",
        ),
        (
            "claim.move",
            {"claim_id": "C02", "from": 3, "to": 2},
            "Moved claim C02 from place 3 to place 2 in the list.",
        ),
        (
            "verdict.carry",
            {"verdict_id": "vd:C07@run:2", "verdict": "unproven", "confirmed_by": "expert:A"},
            "Kept the confirmed verdict on claim C07 from the earlier run.",
        ),
        (
            "verdict.carry",
            {"verdict_id": "vd:C07@run:2", "verdict": "unproven", "was": "supported"},
            "Kept the override on claim C07 from the earlier run.",
        ),
        (
            "challenge.query",
            {"claim_id": "C01", "kind": "none"},
            "No counter-search applies to claim C01.",
        ),
        (
            "evidence.decide",
            {"evidence_id": "ev:asm:C05:quote:ab12|msg:item1:Chats!7|ff", "status": "dismissed"},
            "Dismissed an evidence item on claim C05.",
        ),
        (
            "evidence.decide",
            {
                "evidence_id": "ev:asm:C05:quote:ab12|m|f",
                "status": "accepted",
                "reason": "Read it.",
            },
            "Accepted an evidence item on claim C05: Read it.",
        ),
        (
            "verdict.confirm",
            {"verdict_id": "vd:C07@run:1", "verdict": "unproven", "note": None},
            "Confirmed the verdict on claim C07.",
        ),
        (
            "verdict.override",
            {
                "verdict_id": "vd:C07@run:1",
                "verdict": "unproven",
                "was": "supported",
                "note": "Why.",
            },
            "Overrode the verdict on claim C07 to unproven (it was supported): Why.",
        ),
        (
            "exhibit_match",
            {"excerpts_found": 2, "excerpts_not_found": 1},
            "Matched an exhibit against the records: 2 excerpts found, 1 not found in the files "
            "searched, which this entry does not name.",
        ),
        # with the files it was matched against, so "not found" is read against them
        (
            "exhibit_match",
            {"excerpts_found": 2, "excerpts_not_found": 1, "source_ids": ["item1", "item2"]},
            "Matched an exhibit against the records of item1, item2: 2 excerpts found, "
            "1 not found in those files.",
        ),
        # an override back to the rules' own verdict has a note and no `was`
        (
            "verdict.carry",
            {"verdict_id": "vd:C07@run:2", "verdict": "unproven", "note": "Read again."},
            "Kept the override on claim C07 from the earlier run.",
        ),
        # an accept, a removal and a put back store no text: none is a rewording
        (
            "claim.status",
            {
                "claim_id": "C02",
                "was": "accepted",
                "status": "accepted",
                "text": None,
                "was_text": "a",
            },
            "Changed claim C02.",
        ),
        (
            "identity.decide",
            {"link_id": "l1", "status": "rejected", "was": "proposed", "note": "Saved as S."},
            "Set an identity link to rejected (it was proposed): Saved as S.",
        ),
        (
            "testability.reject",
            {"claim_id": "D02", "reason": "Not what it says."},
            "Rejected the proposed check for claim D02: Not what it says.",
        ),
        # a claim id typed by hand may hold a bar
        (
            "evidence.decide",
            {"evidence_id": "ev:asm:claim:para:x|2:quote:ab|msg|ff", "status": "accepted"},
            "Accepted an evidence item on claim claim:para:x|2.",
        ),
        ("view", {"page": "/claims"}, "Opened the page /claims."),
    ],
)
def test_an_entry_reads_as_one_sentence(action, payload, words) -> None:
    assert _text(log_words.sentence(action, payload)) == words
    assert _text(log_words.say(action, json.dumps(payload))) == words


def test_the_claim_is_read_out_of_an_id_whatever_the_claim_id_holds() -> None:
    """A claim the model proposed has colons in its id; the id is read as core builds it."""
    cid = "claim:para:d5661ccd5bf38cb1:1:7:2"
    ev = {"evidence_id": f"ev:asm:{cid}:quote:ab12cd34|msg:item1:Chats!7|ff00", "status": "open"}
    assert _text(log_words.sentence("evidence.decide", ev)) == (
        f"Reopened an evidence item on claim {cid}."
    )
    vd = {"verdict_id": f"vd:{cid}@run:20261125T094638Z", "note": ""}
    assert _text(log_words.sentence("verdict.confirm", vd)) == (
        f"Confirmed the verdict on claim {cid}."
    )
    # an id of another shape names no claim, so the sentence names none
    for odd in (
        {"evidence_id": "ev:other"},
        {"evidence_id": "ev:asm:C01"},
        {"verdict_id": "vd:C01"},
    ):
        assert "claim" not in log_words.sentence("flag.add", odd)


def test_a_list_of_steps_says_each_without_its_reason(app) -> None:
    """Activity lists steps one to a row: the sentence without the reason a person gave, which
    the Audit log says in full."""
    ev = {"evidence_id": "ev:asm:C05:quote:ab12cd34|msg:item1:Chats!7|ff00", "status": "accepted"}
    full = log_words.sentence("evidence.decide", {**ev, "reason": "read the same way"})
    brief = log_words.sentence("evidence.decide", {**ev, "reason": "read the same way"}, brief=True)
    assert _text(full) == "Accepted an evidence item on claim C05: read the same way"
    assert _text(brief) == "Accepted an evidence item on claim C05."
    noted = {"verdict_id": "vd:C05@run:20261125T094638Z", "note": "agreed"}
    assert _text(log_words.sentence("verdict.confirm", noted, brief=True)) == (
        "Confirmed the verdict on claim C05."
    )
    # the demo's Activity page says the scripted decisions that way; the Audit log keeps the reason
    reason = "Scripted demo review"
    activity = _get(app, "/activity", all="1")
    assert "Accepted an evidence item on claim " in activity and reason not in _text(activity)
    assert reason in _text(_get(app, "/log", all="1"))


def _format_entry(importer: str, name: str, version: str | None) -> dict[str, object]:
    """An import.format payload as core/ingest/tested.py writes it."""
    return tested.FormatCheck("src1", "a.ufdr", importer, name, "report version", version).payload()


def test_a_format_check_reads_in_the_stored_notice_word_for_word() -> None:
    """The notice says what was and was not tested and no more; the row says it whole and
    never says "tested with Mabillon" in words of its own."""
    entry = _format_entry("ufdr", "Cellebrite UFDR", "7.48")
    assert entry["tested"] is True
    row = log_words.sentence("import.format", entry)
    assert _text(row) == f"Checked the export format of src1. {entry['notice']}"
    assert "Counts not yet compared with Cellebrite Reader" in row
    assert "Not tested on your case data" in row
    assert "tested with Mabillon" not in row

    odd = _format_entry("ufdr", "Cellebrite UFDR", "9.9 deleted")
    assert odd["tested"] is False
    row = log_words.sentence("import.format", odd)
    assert _text(row) == f"Checked the export format of src1. {odd['notice']}"
    assert "Check results against the source tool" in row
    # the stated version is the export's own text: cited, as the report cites it
    assert f"report version {q('9.9 deleted')} has not been tested" in row
    check_report_text(row)

    unstated = _format_entry("axiom", "Magnet AXIOM report", None)
    row = log_words.sentence("import.format", unstated)
    assert _text(row) == f"Checked the export format of src1. {unstated['notice']}"
    assert "Check results against the source tool" in row

    # a version that cannot be placed exactly is still never left as the tool's words
    moved = {**odd, "notice": "Untested: 9.9 deleted (9.9 deleted)."}
    row = log_words.sentence("import.format", moved)
    assert _text(row) == "Checked the export format of src1. Untested: 9.9 deleted (9.9 deleted)."
    check_report_text(row)


def test_a_list_of_steps_keeps_what_turns_on_a_reason_being_given() -> None:
    """brief drops a reason's words, not the fact that one was given."""
    carried = {"verdict_id": "vd:C07@run:2", "verdict": "unproven", "note": "Read again."}
    assert _text(log_words.sentence("verdict.carry", carried, brief=True)) == (
        "Kept the override on claim C07 from the earlier run."
    )
    assert "Read again" not in log_words.sentence("verdict.carry", carried, brief=True)


def test_an_expert_named_like_a_role_keeps_the_stored_form() -> None:
    assert records.by("expert:Dana Reyes") == "Dana Reyes"
    for actor in ("expert:system", "expert:Counsel", "expert:counsel:Dana Reyes", "expert:ai"):
        assert records.by(actor) == actor
    for actor in ("system", "counsel:Dana Reyes", "ai:reviewer", ""):
        assert records.by(actor) == actor
    assert records.by(None) == ""


def test_counsels_acceptance_never_reads_as_an_experts() -> None:
    said = _text(log_words.sentence("evidence.decide", {"status": "counsel_accepted"}))
    assert said == "Accepted, as counsel, an evidence item."
    # a status this screen has no word for is shown as stored, cited
    odd = log_words.sentence("evidence.decide", {"status": "ai_accepted"})
    assert f"Set to {q('ai_accepted')}" in odd


def test_text_a_person_or_a_source_wrote_is_marked_as_theirs() -> None:
    """The tool's own words never carry a banned word; a name that does is shown as cited
    text, and a reason an expert typed as their own words, which the page check leaves out."""
    name = "deleted <leader>"
    for action, key in (
        ("case.create", "name"),
        ("person.add", "name"),
        ("exhibit_add", "label"),
        ("case.import", "original_name"),
        ("stipulation.confirm", "statement"),
    ):
        said = log_words.sentence(action, {key: name})
        assert q(name) in said
        assert "deleted" not in re.sub(r'<span class="q">.*?</span>', "", said)
    for action, key in (("evidence.decide", "reason"), ("verdict.override", "note")):
        typed = log_words.sentence(action, {"status": "dismissed", key: name})
        assert typed.endswith(f": {fmt.said(name)}")
        check_report_text(typed)


def test_an_entry_this_screen_has_no_sentence_for_is_left_to_its_action_id() -> None:
    assert log_words.sentence("some.new_action", {"a": 1}) == ""
    assert log_words.sentence("claim.add", ["not", "an", "object"]) == ""
    assert log_words.say("claim.add", "{not json") == ""
    # an older or odd payload still gets a row
    assert _text(log_words.sentence("claim.add", {})) == "Added a claim."
    assert _text(log_words.sentence("exhibit_match", {"excerpts_found": True})) == (
        "Matched an exhibit against the records."
    )
    assert _text(log_words.sentence("pipeline.claim", {"done": "1"})) == "Audited."


# ---------------------------------------------------------------- audit log page


def test_every_log_row_says_what_happened_and_folds_the_stored_entry(app, conn) -> None:
    page = _get(app, "/log", all="1", views="1")
    stored = conn.execute(
        "SELECT seq, at_utc, action, payload_json FROM audit_log ORDER BY seq"
    ).fetchall()
    rows = (
        page.split("<table class='logtable'>", 1)[1].split("</table>", 1)[0].split("<tr><td>")[1:]
    )
    by_seq = {int(r.split("</td>", 1)[0]): r for r in rows}
    # a page view taken while this page was drawn may be newer than the read above
    assert set(by_seq) >= {seq for seq, *_ in stored} or len(by_seq) >= len(stored) - 1
    said = 0
    for seq, at, action, payload in stored:
        row = by_seq.get(seq)
        if row is None:
            continue
        view, fold = row.split("<details><summary>Full entry</summary>", 1)
        # the stored entry, as the hash chain covers it: action id, time in full, payload
        assert f"<div class='mono'>{e(action)} · {e(at)}</div>" in fold
        assert f"<div class='mono'>{q(payload)}</div>" in fold
        sentence = log_words.say(action, payload)
        if sentence:
            assert f"<td>{sentence}</td>" in view
            said += 1
        else:
            assert f"<td><span class='mono'>{e(action)}</span> <span class='mono short'>" in view
        assert records.stamp(at) in view
    assert said >= 20
    assert "<th>What happened</th><th>Stored entry</th>" in page


def test_an_entry_with_no_sentence_keeps_its_id_and_the_start_of_its_payload(
    app, conn, monkeypatch
) -> None:
    """An action this screen has no sentence for still shows what its entry holds without
    opening the fold, as every row did before."""
    monkeypatch.delitem(log_words.SENTENCES, "claim.add")
    (payload,) = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'claim.add' ORDER BY seq LIMIT 1"
    ).fetchone()
    page = _get(app, "/log", all="1")
    rows = [r for r in page.split("<tr><td>") if "<span class='mono'>claim.add</span> " in r]
    assert rows and "Added claim" not in page.split("<table class='logtable'>", 1)[1]
    view = rows[-1].split("<details><summary>Full entry</summary>", 1)[0]
    assert "<span class='mono short'>" in view and e(payload[:120]) in view


def test_the_demo_log_reads_in_sentences(app, conn) -> None:
    """Every kind of entry the demo case writes has a sentence."""
    actions = {a for (a,) in conn.execute("SELECT DISTINCT action FROM audit_log")}
    assert actions >= {"case.create", "import", "pipeline.claim", "evidence.decide"}
    assert actions <= set(log_words.SENTENCES)


# ---------------------------------------------------------------- case page


def test_the_record_is_two_lines_with_its_details_one_fold_away(app) -> None:
    page = _get(app, "/")
    record = page.split("<h2 id='record'>For the record</h2>", 1)[1]
    line = record.split("<p class='rec-line'>", 1)[1].split("</p>", 1)[0]
    # the demo's verdicts were re-run after its review: the line dates the audit by the run the
    # evidence came from, and says how long after it the rules ran again
    c = connect(app.case_db)
    try:
        run = pipeline.view_run(c)
        source = c.execute(
            "SELECT started_at_utc FROM pipeline_runs WHERE id = ?", (run["evidence_from_run"],)
        ).fetchone()[0]
        entries = c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    finally:
        c.close()
    assert run["mode"] == "rules_only" and source != run["started_at_utc"]
    said = _text(line)
    assert said.startswith(f"Audited {parts.clock(source)} ({parts.utc(source)}), ")
    assert re.search(r"verdicts updated \d+ seconds? later\. Rules [\d.]+\. ", said), said
    assert re.search(r"Audit log intact, [\d,]+ entries\.$", said), said
    assert entries >= int(re.search(r"([\d,]+) entries", said)[1].replace(",", ""))
    fold = record.split("<summary>Audit, versions and flags</summary>", 1)[1]
    fold = fold.split("</details>", 1)[0]
    for row in ("Latest run", "Started (UTC)", "Versions", "Audit log", "Flags"):
        assert f"<dt>{row}</dt>" in fold
    assert run["run_id"] in fold and run["started_at_utc"] in fold and "hash chain" in fold
    in_view = re.sub(r"<details.*?</details>", "", record, flags=re.S)
    assert "<dt>" not in in_view and run["run_id"] not in in_view


@pytest.mark.parametrize(
    "after, said",
    [
        (1, "1 second later"),
        (59, "59 seconds later"),
        (60, "1 minute later"),
        (3599, "59 minutes later"),
        (3600, "Dec 25, 2026"),
        (-5, "Dec 25, 2026"),
    ],
)
def test_a_re_run_is_dated_by_how_long_after_the_audit_it_was(after: int, said: str) -> None:
    """Within an hour as so many seconds or minutes later, else by its own time, in UTC too. A
    clock set back between the two gives a time, never "-5 seconds later"."""
    from ui.overview_page import _later

    first = datetime(2026, 12, 25, 18, 0, tzinfo=UTC)
    again = (first + timedelta(seconds=after)).isoformat()
    out = _text(_later(first.isoformat(), again))
    assert said in out and ("UTC" in out) == (not 0 <= after < 3600)


# ---------------------------------------------------------------- set up: claims


def _claims_list(page: str) -> tuple[str, str]:
    """The fold with every claim in one list: its opening tag with its title, and its rows."""
    fold = page.split("<details id='claims-table'", 1)[1]
    head, rest = fold.split("</summary>", 1)
    return html.unescape(head), rest.split("</details>", 1)[0]


def test_after_an_audit_the_claims_list_folds_and_a_form_reopens_it(app, conn) -> None:
    n = conn.execute("SELECT COUNT(*) FROM claims WHERE status != 'removed'").fetchone()[0]
    page = _get(app, "/setup", open="claims")
    head, rows = _claims_list(page)
    assert head == f"><summary>All {n} claims in one list: change the order"  # shut
    ids = [i for (i,) in conn.execute("SELECT id FROM claims WHERE status != 'removed'")]
    for cid in ids:  # every claim is still on the page, on its own row
        assert rows.count(f"<li id='row-{e(cid)}'") == 1
        # its form comes back with the list open, at its row
        assert f'name="next" value="/setup?open=claims&amp;claims=1#row-{e(cid)}"' in rows
    assert rows.count("<li id='row-") == rows.count('name="next"') == n
    # what stands outside the fold comes back to the step, with the list shut
    outside = opened(page).split("<details id='claims-table'", 1)[0]
    assert "claims=1" not in outside

    head, rows = _claims_list(_get(app, "/setup", open="claims", claims="1"))
    assert head.startswith(" open><summary>") and rows.count("<li id='row-") == n
    # an audited case opens on its five rows; the list is one step from them
    assert "id='claims-table'" not in _get(app, "/setup")
    assert "href='/setup?open=claims'" in step_row(_get(app, "/setup"), "claims")


@pytest.mark.parametrize("kind", ["audit", "propose", "model_check"])
def test_the_claims_list_never_stands_on_a_page_that_reloads_itself(app, kind) -> None:
    """A reload would close a list opened by hand. The step a job works on updates itself and
    holds no list; the list, asked for, stands still and says what the job keeps shut."""
    busy = having(job=at_work(kind))
    assert "http-equiv='refresh'" in drawn_named(app, "", busy)
    assert "id='claims-table'" not in drawn_named(app, "", busy)
    listed = drawn_named(app, "claims", busy, claims="1")
    assert "http-equiv='refresh'" not in listed
    head, rows = _claims_list(listed)
    assert head.startswith(" open><summary>") and "<li id='row-" in rows
    assert ('action="/claims/move"' in rows) == (kind != "audit")


def drawn_named(app: App, step: str, change, **query: str) -> str:  # noqa: ANN001
    """Set up in this state, for an examiner who has given a name (it is asked for first)."""
    app.set_expert("Dana Reyes")
    try:
        return drawn(app, step, change, **query)
    finally:
        app.expert = None


def test_the_way_back_to_the_open_table_is_not_stored_with_the_view(app, conn) -> None:
    """`claims=1` only draws the table open: the view is stored as a view of /setup, with
    no field counted as one the page does not read."""
    _get(app, "/log")  # another page, so the next one is a new view
    _get(app, "/setup", claims="1")
    (payload,) = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'view' ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    stored = json.loads(payload)
    assert stored["page"] == "/setup"
    assert "query_left_out" not in stored and "query" not in stored


def test_a_claim_waiting_for_a_decision_is_in_view_and_in_the_list(app) -> None:
    c = connect(app.case_db)
    cid, said = c.execute(
        "SELECT id, text FROM claims WHERE status = 'accepted' ORDER BY id"
    ).fetchone()
    try:
        c.execute("UPDATE claims SET status = 'proposed' WHERE id = ?", (cid,))
        c.commit()
        assert "1 proposed claim still needs your decision" in _text(
            step_row(_get(app, "/setup"), "claims")
        )
        # the step opens at the claim's own paragraph, the claim in no fold
        page = _get(app, "/setup", open="claims")
        assert "Step 3 of 5: check the claims" in _text(drawn_named(app, "claims", having()))
        assert f"<li id='claim-{e(cid)}'>" in page and said in in_view(opened(page))
        head, rows = _claims_list(page)
        assert head.endswith(": change the order, or accept every one")
        assert "Accept the 1 proposed claim as written</button>" in rows
        # the list's own forms come back to it drawn open
        assert f'name="next" value="/setup?open=claims&amp;claims=1#row-{e(cid)}"' in rows
        assert 'name="next" value="/setup?open=claims&amp;claims=1#claims-table"' in rows
    finally:
        c.execute("UPDATE claims SET status = 'accepted' WHERE id = ?", (cid,))
        c.commit()
        c.close()

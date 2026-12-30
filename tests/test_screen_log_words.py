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
from core.audit import near_miss
from core.audit.invariants import check_report_text
from core.casework import cases
from core.db import connect
from core.ingest import tested
from core.report import fmt
from core.report.fmt import e, q
from eval import demo
from tests.test_read_more_setup import at_work, drawn, having, in_view, opened, step_row
from ui import log_steps, log_words, parts, records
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
            "Read item1.xlsx: 1,031 messages, 1 call, 8 contacts.",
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
            "Logged hashes of the rows stored from item1: 1,032 rows in 2 tables.",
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
            "Re-ran the verdicts by the rules. From the decisions so far; no model ran.",
        ),
        # with who asked for it: the entry itself is Mabillon's
        (
            "pipeline.run",
            {"mode": "rules_only", "requested_by": "expert:Pat Examiner"},
            "Re-ran the verdicts by the rules. From the decisions so far; no model ran. Asked for "
            "by Pat Examiner.",
        ),
        (
            "pipeline.run",
            {},
            "Finished the audit. This entry carries the time the audit started.",
        ),
        (
            "pipeline.run",
            {"finished_at_utc": "2026-11-25T09:31:07.5Z"},
            "Finished the audit. This entry carries the time the audit started. It ended at "
            "Nov 25, 2026, 9:31:07 AM UTC.",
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
            "Audited claim D03 (23 of 23). No check settles it. The stored entry says why.",
        ),
        *(  # the sentences core opens a reason with are said as they stand, without the refusals
            (
                "pipeline.claim",
                {"claim_id": "D03", "done": 23, "total": 23, "not_tested": f"{x} Refused: why."},
                f"Audited claim D03 (23 of 23). {x}",
            )
            for x in (pipeline.NOT_TESTED, pipeline.MAYBE_SPOKEN)
        ),
        (
            "pipeline.claim",
            {"claim_id": "C04", "done": 4, "total": 23, "unlabeled": "Evidence was not sent."},
            "Audited claim C04 (4 of 23). Its evidence was not labeled. The stored entry says why.",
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
            "Looked for records that speak against claim C03: 1 record found. Searched a window.",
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
            "Looked for records that speak against claim C03: 0 records found. Searched messages "
            "on item1, on every app it does not name.",
        ),
        # this search reads what each file covers, so what it counts is files, never records
        (
            "challenge.query",
            {
                "claim_id": "C03",
                "kind": "curated",
                "total": 1,
                "searched": "Read the stated coverage of \x02item1.xlsx\x03.",
            },
            "Checked what the files behind claim C03 cover: 1 file may not hold every record. Read "
            "the stated coverage of item1.xlsx.",
        ),
        (
            "challenge.query",
            {"claim_id": "C03", "kind": "curated", "total": 0},
            "Checked what the files behind claim C03 cover: none is marked as holding only a part.",
        ),
        (
            "claim.status",
            {"claim_id": "C02", "was": "edited", "status": "edited", "text": "b", "was_text": "a"},
            "Reworded claim C02.",
        ),
        (
            "claim.type",
            {"claim_id": "C02", "claim_type": "timing", "was": "content_meaning", "words": "met"},
            "Set the type of claim C02 from content meaning back to timing, "
            "the type the AI gave it.",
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
            "No search for records against claim C01 applies to this kind of claim, so nothing "
            "was searched.",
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
            "Searched files this entry does not name for the messages in an exhibit: 2 of 3 found.",
        ),
        # with the files it was matched against, so "not found" is read against them
        (
            "exhibit_match",
            {"excerpts_found": 2, "excerpts_not_found": 1, "source_ids": ["item1", "item2"]},
            "Searched item1 and item2 for the messages in an exhibit: 2 of 3 found, 1 not found "
            "in those files.",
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
            "Rejected the agent's proposal of what to check for claim D02: Not what it says.",
        ),
        # a claim id typed by hand may hold a bar
        (
            "evidence.decide",
            {"evidence_id": "ev:asm:claim:para:x|2:quote:ab|msg|ff", "status": "accepted"},
            "Accepted an evidence item on claim claim:para:x|2.",
        ),
        # a page by the name in its title, with the claim or record it showed
        ("view", {"page": "/claims"}, "Opened Claims."),
        ("view", {"page": "/claim", "id": "C16"}, "Opened claim C16."),
        ("view", {"page": "/evidence", "claim_id": "C16"}, "Opened a record on claim C16."),
        (
            "view",
            {"page": "/timeline", "query": {"claim": "C16"}},
            "Opened Timeline for claim C16.",
        ),
        ("view", {"page": "/a-page-of-later"}, "Opened /a-page-of-later."),
        ("case.backup", {"files": 3, "to": "/media/usb"}, "Backed up the case: 3 files."),
        (
            "case.encrypt",
            {"database": "encrypted", "inputs_encrypted": 1},
            "Encrypted the case: its database and 1 file.",
        ),
        (
            "case.encrypt",
            {"database": "already encrypted", "inputs_encrypted": 2},
            "Finished encrypting the case: 2 more files. Its database was encrypted before.",
        ),
        ("case.passphrase", {}, "Changed the case's passphrase."),
        (
            "case.recovery_key",
            {},
            "Replaced the case's recovery key. The old one no longer opens the case.",
        ),
        (
            "case.event.add",
            {"name": "the drop", "first_day": "2026-03-10", "last_day": "2026-03-12"},
            "Added the event the drop, Mar 10, 2026 to Mar 12, 2026.",
        ),
        (
            "case.event.remove",
            {"name": "the drop", "first_day": "2026-03-10", "last_day": "2026-03-10"},
            "Removed the event the drop, Mar 10, 2026.",
        ),
        (
            "case.remove_file",
            {"file_name": "item1.xlsx", "claims_removed": [], "reason": "The wrong export."},
            "Removed the file item1.xlsx from the case: The wrong export.",
        ),
        # an import Mabillon took back itself: its reason is no person's
        (
            "case.remove_file",
            {"file_name": "a.pdf", "reason": "refused on import: a.pdf holds no report tables"},
            "Took the file a.pdf back out: Mabillon could not use it.",
        ),
        (
            "claims.proposed",
            {"paragraphs": ["p1", "p2"], "claims": ["c1"], "drops": []},
            "Read 2 paragraphs of the government's document and proposed 1 claim. Nothing is used "
            "until a person accepts it.",
        ),
        (
            "claims.proposed",
            {"paragraphs": ["p1"], "claims": [], "drops": []},
            "Read 1 paragraph of the government's document and proposed no claim.",
        ),
        (
            "stipulation.confirm",
            {"statement": "Daniel Petrov used Apple iPhone 13 (A2482) (dev:item1)."},
            "Confirmed a stipulation: Daniel Petrov used Apple iPhone 13 (A2482).",
        ),
        ("stipulation.withdraw", {"stipulation_id": "s1"}, "Withdrew a stipulation."),
        ("exhibit_remove", {"label": "Exhibit 4"}, "Removed the exhibit Exhibit 4."),
        (
            "set_cloud",
            {"allowed": True, "csam": False},
            "Allowed cloud AI for this case: Claude, through Anthropic.",
        ),
        (
            "set_cloud",
            {"allowed": False, "csam": False},
            "Set this case's AI to run on this computer.",
        ),
        (
            "set_cloud",
            {"allowed": False, "csam": True},
            "Set this case's AI to run on this computer. The case was marked as concerning sexual "
            "material or conduct involving a minor.",
        ),
        (
            "cloud.sent",
            {"attempt": 1, "request": {"model": "m-1"}},
            "Sent a request to m-1. The stored entry holds it word for word.",
        ),
        (
            "cloud.sent",
            {"attempt": 2, "request": {"model": "m-1"}},
            "Sent the request again, try 2, to m-1. The stored entry holds it word for word.",
        ),
        (
            "cloud.received",
            {"model": "m-1", "input_tokens": 1900, "output_tokens": 60, "refused": None},
            "Received the answer from m-1: 1,900 tokens read, 60 written.",
        ),
        # an answer that came and was not used never reads as one that was
        (
            "cloud.received",
            {"model": "m-1", "input_tokens": 1900, "refused": "the answer was cut off"},
            "Did not use the answer from m-1: the answer was cut off.",
        ),
        (
            "pipeline.halted",
            {"error": "found still marked running", "stopped": True},
            "Found an audit that had not finished when Mabillon last closed, and marked it as "
            "stopped.",
        ),
        (
            "pipeline.halted",
            {"error": "stopped by expert:Pat Examiner after 5 of 23 claims", "stopped": True},
            "Pat Examiner stopped the audit after 5 of 23 claims. This entry carries the time the "
            "audit started.",
        ),
        (
            "pipeline.halted",
            {"error": "stopped because the case closed after 1 of 23 claims", "stopped": True},
            "The audit stopped after 1 of 23 claims, because the case closed. This entry carries "
            "the time the audit started.",
        ),
        (
            "pipeline.halted",
            {"error": "ValueError: no labels", "stopped": False},
            "The audit stopped before it finished: ValueError: no labels. This entry carries the "
            "time the audit started.",
        ),
        (
            "pipeline.halted",
            {"error": "C01: no core assumptions"},
            "The verdicts could not be re-run. C01: no core assumptions",
        ),
        (
            "testability.repair",
            {"claim_id": "D02", "outcome": "proposed"},
            "The agent proposed what to check for claim D02. Nothing is used until a person "
            "accepts it.",
        ),
        (
            "testability.repair",
            {"claim_id": "D02", "outcome": "refused"},
            "The agent's proposal of what to check for claim D02 was not used: Mabillon's own "
            "checks refused it.",
        ),
        (
            "testability.accept",
            {"claim_id": "D02", "reason": "It fits."},
            "Accepted the agent's proposal of what to check for claim D02: It fits.",
        ),
        (
            "testability.confirm",
            {"claim_id": "D02", "reason": "None there."},
            "Confirmed a failed check on claim D02, from what the agent proposed: None there. It "
            "counts against the claim from the next time the verdicts are re-run.",
        ),
        (
            "rationale.acknowledge",
            {"evidence_id": "ev:asm:C05:quote:ab|m|f", "word": "leader"},
            "Acknowledged that the model's note on a record of claim C05 is not shown: it uses the "
            "word “leader”.",
        ),
        ("identity.link", {"note": "Same number."}, "Linked an account to a person: Same number."),
        (
            "identity.propose",
            {"added": ["l1", "l2"], "removed": []},
            "Proposed 2 links between an account and a person. Each stays proposed until an expert "
            "confirms it.",
        ),
        (
            "identity.propose",
            {"added": [], "removed": ["l1"]},
            "Took back 1 proposed link: a name behind it changed.",
        ),
        ("person.remove", {"name": "Mara"}, "Removed the person Mara."),
        ("person.alias.add", {"name": "Mara", "alias": "M"}, "Added another name for Mara: M."),
        (
            "person.alias.remove",
            {"name": "Mara", "alias": "M"},
            "Removed another name for Mara: M.",
        ),
        (
            "device.names",
            {"label": "Pixel 7", "names": ["Item 1", "the first phone"]},
            "Recorded what the document calls Pixel 7: Item 1 and the first phone.",
        ),
        (
            "device.names",
            {"label": "Pixel 7", "names": []},
            "Took back what the document calls Pixel 7.",
        ),
        (
            "account.names",
            {"identifier": "+1 212 555 0100", "names": ["the 0100 number"]},
            "Recorded what the document calls +1 212 555 0100: the 0100 number.",
        ),
        (
            "device.timezone",
            {"label": "Pixel 7", "zone": "America/New_York"},
            "Gave Pixel 7 the time zone America/New_York, which its extraction does not record.",
        ),
        (
            "device.timezone",
            {"label": "Pixel 7", "zone": None},
            "Took back the time zone given for Pixel 7.",
        ),
        ("flag.withdraw", {"flag_id": "f1"}, "Withdrew a flag."),
        (
            "timeline.settings",
            {"tolerance_min": [5, 1], "gap_hours": [24, 24]},
            "Changed the timeline settings: how far a record may be from a stated time, from 5 "
            "to 1 minute.",
        ),
        ("report.activity", {"include": True}, "Put the examiner activity in the report."),
        ("report.activity", {"include": False}, "Left the examiner activity out of the report."),
        (
            "bundle.export",
            {"file_name": "case.zip"},
            "Exported a reproducibility bundle: case.zip.",
        ),
        (
            "reviewer.rename",
            {"from": "expert:Pat", "to": "expert:Pat Examiner"},
            "Changed the reviewer's name from Pat to Pat Examiner.",
        ),
        (
            near_miss.CONFIRM_ACTION,
            {"claim_id": "C12", "check_name": "nearest_record", "reason": "It is the one meant."},
            "Confirmed a near miss on claim C12: the claim is about that record, and wrong about "
            "it: It is the one meant. It counts against the claim from the next time the verdicts "
            "are re-run.",
        ),
        (
            near_miss.CONFIRM_ACTION,
            {"claim_id": "C12", "check_name": "claim_weekday"},
            "Confirmed that the date in claim C12 is wrong as written. It counts against the claim "
            "from the next time the verdicts are re-run.",
        ),
        (
            near_miss.OPEN_ACTION,
            {"claim_id": "C12", "check_name": "nearest_record"},
            "Left a near miss on claim C12 open.",
        ),
        (
            near_miss.OPEN_ACTION,
            {"claim_id": "C12", "check_name": "claim_weekday"},
            "Left the date in claim C12 open.",
        ),
    ],
)
def test_an_entry_reads_as_one_sentence(action, payload, words) -> None:
    assert _text(log_words.sentence(action, payload)) == words


@pytest.mark.parametrize(
    ("action", "payload", "lines"),
    [
        ("case.backup", {"to": "/media/usb"}, ["To /media/usb"]),
        (
            "case.import",
            {
                "original_name": "affidavit.pdf",
                "left_out": [
                    {"page": 1, "text": "Page 1 of 9", "why": "header or footer"},
                    {"page": 2, "text": "Page 2 of 9", "why": "header or footer"},
                    {"page": 2, "text": "1", "why": "footnote mark"},
                ],
            },
            [
                "Left out as headers or footers, 2 lines: page 1, “Page 1 of 9”; page 2, "
                "“Page 2 of 9”.",
                "Left out as footnote marks, 1 mark: page 2, “1”.",
            ],
        ),
        ("case.remove_file", {"claims_removed": ["C01"]}, ["Gone with it: 1 claim."]),
        (
            "case.remove_file",
            {
                "claims_removed": ["C01", "C02"],
                "links_removed": ["l1"],
                "persons_removed": ["p1"],
                "stipulations_removed": ["s1", "s2"],
            },
            [
                "Gone with it: 2 claims, 1 link to an account, 1 person and 2 withdrawn "
                "stipulations."
            ],
        ),
        (
            "case.remove_file",
            {"reason": "refused on import: a.pdf holds no report tables"},
            ["a.pdf holds no report tables"],
        ),
        (
            "case.event.add",
            {"defined_as": "the week of March 10"},
            ["The document's words: “the week of March 10”"],
        ),
        (
            "set_cloud",
            {"allowed": True, "attestation": "It may."},
            ["The statement made then: “It may.”"],
        ),
        *[
            (
                "cloud.received",
                {"model": "m-1", "raw_sha256": "ab" * 32, "refused": refused},
                ["The stored entry holds the hash of its text, not the text."],
            )
            for refused in (None, "the answer was cut off")
        ],
        (
            "claims.proposed",
            {"paragraphs": ["p1"], "claims": ["c1"], "drops": [{"index": 0}, {"index": 1}]},
            ["2 answers left out. The stored entry says why."],
        ),
        (
            "claim.status",
            {"claim_id": "C01", "was": "edited", "status": "edited", "was_text": "a", "text": "b"},
            ["Before: a", "Now: b"],
        ),
        (
            "pipeline.run",
            {"mode": "rules_only", "skipped": {"C24": "added"}},
            ["Not included: claim C24, added or edited since the audit."],
        ),
        (
            "verdict.carry",
            {"verdict": "unproven", "confirmed_by": "expert:Pat", "note": "Read again."},
            ["Decided by Pat: unproven.", "“Read again.”"],
        ),
        (
            "flag.add",
            {"kind": "wrong_label", "should_be": "not_sure", "record": "Chats row 7"},
            ["The record: “Chats row 7”", "Not sure what it should be."],
        ),
        (
            "person.remove",
            {"name": "Mara", "links_removed": ["l1"], "aliases_removed": ["M", "Mo"]},
            ["Gone with it: 1 link to an account and 2 other names."],
        ),
        (
            "identity.propose",
            {"added": ["l1"], "removed": ["l2", "l3"]},
            ["Took back 2 proposed links: the names behind them changed."],
        ),
        (
            "bundle.export",
            {"scope": {"left_out": 3}, "counsel_confirmed": True, "encrypted": True},
            [
                "It holds what the verdicts rest on. The stored entry counts what it left out.",
                "The person exporting it confirmed that counsel had reviewed what it holds.",
                "It opens only with its own passphrase.",
            ],
        ),
    ],
)
def test_the_audit_log_says_the_rest_of_an_entry_in_quieter_lines(action, payload, lines) -> None:
    said = log_words.tell(action, payload)
    assert said is not None and [_text(line) for line in said.more] == lines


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
    # the demo's Activity says the scripted decisions in words too, without the reason and with
    # a link to where it is: what another person did on a claim, and that person's own page of it
    reason = "Scripted demo review"
    others = _get(app, "/activity", claim="C07")
    name = demo.SCRIPTED_EXPERT.removeprefix("expert:")
    assert f"{name} accepted 3 records in 8 decisions." in _text(others)
    theirs = _get(app, "/activity", claim="C07", who=demo.SCRIPTED_EXPERT)
    assert "8 decisions on 3 records." in theirs
    assert "The reasons given are in the <a href='/log'>Audit log</a>" in theirs
    assert reason not in _text(others) and reason not in _text(theirs)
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
    assert log_words.tell("claim.add", None) is None
    # an older or odd payload still gets a row
    assert _text(log_words.sentence("claim.add", {})) == "Added a claim."
    assert _text(log_words.sentence("exhibit_match", {"excerpts_found": True})) == (
        "Searched files this entry does not name for the messages in an exhibit."
    )
    assert _text(log_words.sentence("pipeline.claim", {"done": "1"})) == "Audited."


# ---------------------------------------------------------------- audit log page


ENTRY = re.compile(r"id='e(\d+)'")


def _entries(page: str) -> dict[int, str]:
    """Each entry the Audit log prints, by its number, with the markup up to the next one."""
    parts = ENTRY.split(page.split("<section class='lg-card'", 1)[1])
    seqs = [int(n) for n in parts[1::2]]
    assert len(seqs) == len(set(seqs))  # an entry is printed once
    return dict(zip(seqs, parts[2::2], strict=True))


def test_every_log_row_says_what_happened_and_folds_the_stored_entry(app, conn) -> None:
    by_seq = _entries(_get(app, "/log", all="1", views="1"))
    log = log_steps.entries(conn)
    names = log_steps.CaseNames(conn, log)
    stored = log_steps.whole(conn, [x.seq for x in log])
    assert set(by_seq) == {x.seq for x in log}
    for x in log:
        view, fold = by_seq[x.seq].split("<dl class='lg-raw'>", 1)
        # the stored entry, as the hash chain covers it, with its own hash and the one before
        raw, before, own = stored[x.seq]
        for name, held in (
            ("Action", q(x.action)),
            ("By", q(x.actor)),
            ("Time", e(x.at)),
            ("Hash", own),
            ("Hash of the entry before", before),
        ):
            assert not held or f"<dt>{name}</dt><dd class='mono'>{held}</dd>" in fold, (x, name)
        assert q(raw) in fold
        # and beside it, what happened: a decision by its record and the part of the claim it was
        # judged for, an added claim by its words, any other entry by its sentence
        if x.action == "evidence.decide":
            assert all(held in view for held in names.judged(x.p["evidence_id"])), x
        elif x.action == "claim.add":
            assert q(x.p["text"]) in view, x
        else:
            told = [log_words.tell(x.action, x.p, names.of(x, under)) for under in (False, True)]
            assert any(t is not None and t.head in view for t in told), x


def test_an_entry_with_no_sentence_keeps_its_id_and_the_start_of_its_payload(
    app, conn, monkeypatch
) -> None:
    """An action this screen has no sentence for still shows what its entry holds without
    opening the fold, as every row did before."""
    monkeypatch.delitem(log_words.SENTENCES, "exhibit_add")
    monkeypatch.delitem(log_words.SENTENCES, "case.create")
    page = _get(app, "/log", all="1")
    for action in ("exhibit_add", "case.create"):  # one inside a step, one that is a row
        seq, payload = conn.execute(
            "SELECT seq, payload_json FROM audit_log WHERE action = ? ORDER BY seq LIMIT 1",
            (action,),
        ).fetchone()
        view = _entries(page)[seq].split("<dl class='lg-raw'>", 1)[0]
        cut = " ..." if len(payload) > 120 else ""
        assert f"{action} {payload[:120]}{cut}" in _text(view)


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

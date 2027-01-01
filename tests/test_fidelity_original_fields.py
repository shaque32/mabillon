"""A value stored wrong at import and printed faithfully (the recheck of 2026-12-30): the citation
tracer holds each stored value to the field of the original file that states it, and not to any
cell of its row. Each wrong value is planted in a case made from a synthetic report."""

from __future__ import annotations

import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core import pipeline
from core.contracts import ClaimType, DocKind
from core.db import apply_schema, connect
from core.ingest.govdoc import PdfGovDocIngester
from core.ingest.leapp import LeappImporter
from core.ingest.ufdr import UfdrImporter
from core.review import actions
from eval.fidelity import original_fields as of
from eval.fidelity import trace_citations as tc
from eval.pipeline_fakes import fake_components
from eval.synthetic import govdocs, leapp
from eval.synthetic import ufdr as G
from eval.synthetic.govdocs import Para

ME = "expert:Dana Reyes"
NY = "America/New_York"
A, B, C = (("+15550001111", "Ann"), ("+15550002222", "Ben"), ("+15550003333", "Cy"))
SAID = "On January 15, 2024 Ann wrote to Ben."
NEXT = "Ann called Ben that night."


def _at(minute: int) -> str:
    return G.iso_local(datetime(2024, 1, 15, 19, minute, 0, tzinfo=UTC), 0)


def _message(k: int, sender, to, body: str, *more: str) -> str:
    return G.model(
        "InstantMessage",
        G.field("Source", "Signal"),
        G.one("From", G.party(*sender, owner=sender is A, role="From")),
        G.many("To", [G.party(*to, owner=to is A, role="To")]),
        G.field("Body", body),
        G.ts_field("TimeStamp", _at(k)),
        G.ts_field("DateRead", _at(k + 20)),
        *more,
        id=f"m{k}",
    )


def _chat(key: str, name: str, people, *messages: str) -> str:
    return G.model(
        "Chat",
        G.field("Source", "Signal"),
        G.field("Id", key),
        G.field("Name", name),
        G.many("Participants", [G.party(*p, owner=p is A) for p in people]),
        G.many("Messages", messages, "InstantMessage"),
        id=key,
    )


def _call(k: int, sender, to, status: str, seconds: int) -> str:
    return G.model(
        "Call",
        G.field("Source", "Signal"),
        G.field("Direction", "Outgoing" if sender is A else "Incoming"),
        G.field("Status", status),
        G.ts_field("TimeStamp", _at(k)),
        G.field("Duration", f"00:00:{seconds:02d}"),
        G.many(
            "Parties",
            [
                G.party(*sender, owner=sender is A, role="From"),
                G.party(*to, owner=to is A, role="To"),
            ],
        ),
        id=f"k{k}",
    )


def _audited(tmp: Path, importer, pack: Path) -> tuple[Path, Path, Path]:
    db, pdf = tmp / "small.db", tmp / "doc.pdf"
    c = connect(db)
    apply_schema(c)
    importer(source_id="p1").import_source(pack, c)
    page = (Para(govdocs.AFFIDAVIT_TITLE, heading=True), Para(SAID, 1), Para(NEXT, 2))
    govdocs._write(govdocs._layout(page, indent_style=False), pdf, "affidavit")
    _, read = PdfGovDocIngester(DocKind.AFFIDAVIT).ingest(pdf, c)
    para = next(p for p in read if SAID[:20] in p.text)
    actions.add_claim(c, "C01", para.id, SAID, ClaimType.COMMUNICATION, ME)
    pipeline.run_audit(c, fake_components(accept=False))
    c.commit()
    c.close()
    return db, pack, pdf


@pytest.fixture(scope="module")
def ufdr(tmp_path_factory) -> tuple[Path, Path, Path]:
    tmp = tmp_path_factory.mktemp("ufdr")
    chats = [
        _chat("c1", "Dinner", (A, B), _message(1, A, B, "hi Ben"), _message(2, B, A, "hi Ann")),
        _chat("c2", "Work", (A, C), _message(3, C, A, "at five")),
    ]
    calls = [_call(30, A, B, "Established", 42), _call(31, B, A, "Missed", 0)]
    meta = [
        ("DeviceInfoSelectedManufacturer", "Acme"),
        ("DeviceInfoSelectedDeviceName", "Phone 5"),
    ]
    pack = G.write_package(tmp / "p1.ufdr", G.report_xml({"Chat": chats, "Call": calls}, meta))
    return _audited(tmp, UfdrImporter, pack)


def _wrong(case, tmp_path: Path, *changes: str) -> list[tuple[str, str]]:
    db = tmp_path / "small.db"
    shutil.copy(case[0], db)
    c = sqlite3.connect(db)
    for sql in changes:
        assert c.execute(sql).rowcount > 0, sql
    c.commit()
    c.close()
    with tc.Tracer(db, {"p1": case[1]}, {"p1": NY}, None, case[2], None) as t:
        rep = tc.Report()
        t.fields(set(t.recs), rep)
        t.originals(rep)
    return [(f.shown, f.detail) for f in rep.findings if f.kind in tc.MISMATCH]


def test_a_report_imported_right_has_none(ufdr, tmp_path) -> None:
    assert _wrong(ufdr, tmp_path) == []


ACCOUNT = "(SELECT id FROM accounts WHERE identifier = '{}' AND app = 'Signal')"
ANN, BEN = ACCOUNT.format(A[0]), ACCOUNT.format(B[0])
MSG = "(SELECT id FROM messages WHERE body = 'hi Ben')"
FAULTS = {
    "the time it was read": (
        "its row says it was sent",
        "UPDATE messages SET ts_utc = '2024-01-15T19:21:00Z', ts_raw = (SELECT "
        "replace(ts_raw, '19:01', '19:21') FROM messages WHERE body = 'hi Ben')"
        " WHERE body = 'hi Ben'",
    ),
    "sent by the one it went to": (
        f"its row names {A[0]}",
        f"UPDATE messages SET sender_account_id = {BEN} WHERE body = 'hi Ben'",
    ),
    "received by its sender": (
        f"its row names {B[0]}",
        f"UPDATE message_recipients SET account_id = {ANN} WHERE message_id = {MSG}",
    ),
    "no direction": (
        "its original row says outgoing",
        "UPDATE messages SET direction = 'unknown' WHERE body = 'hi Ben'",
    ),
    "in another conversation": (
        "its own chat has another id",
        "UPDATE messages SET thread_id = (SELECT thread_id FROM messages WHERE body = 'at five')"
        " WHERE body = 'hi Ben'",
    ),
    "another conversation's title": (
        "its own chat has no such name",
        "UPDATE threads SET title = 'Dinner' WHERE title LIKE '%Work%' OR title LIKE '%Cy%'",
    ),
    "caller and callee swapped": (
        f"its row names {A[0]}",
        "UPDATE calls SET from_account_id = to_account_id, to_account_id = from_account_id"
        " WHERE duration_s = 42",
    ),
    "an answered call missed": (
        "its row says the call was answered",
        "UPDATE calls SET direction = 'missed' WHERE duration_s = 42",
    ),
    "a missed call answered": (
        "its row says the call was not taken",
        "UPDATE calls SET direction = 'incoming' WHERE direction = 'missed'",
    ),
    "another file's hash": (
        "the file's is",
        "UPDATE sources SET sha256 = substr(sha256, 2) || '0' WHERE id = 'p1'",
    ),
    "a full extraction": (
        "the file's own words make it unknown",
        "UPDATE sources SET fidelity = 'full_extraction' WHERE id = 'p1'",
    ),
    "a physical extraction": (
        "the file says",
        "UPDATE sources SET extraction_type = 'physical' WHERE id = 'p1'",
    ),
    "another phone": (
        "the file gives no",
        "UPDATE devices SET model = 'Acme Phone 6', label = 'Acme Phone 6'",
    ),
    "a verdict its reasons do not give": (
        "make it unproven",
        "UPDATE verdicts SET verdict = 'contradicted'",
    ),
}


@pytest.mark.parametrize("name", FAULTS)
def test_a_value_stored_wrong_is_named(ufdr, tmp_path, name: str) -> None:
    why, change = FAULTS[name]
    found = _wrong(ufdr, tmp_path, change)
    assert any(why in detail for _, detail in found), found


def test_a_paragraph_is_on_the_page_the_document_has_it_on(ufdr, tmp_path) -> None:
    found = _wrong(ufdr, tmp_path, "UPDATE govdoc_paragraphs SET page = 2 WHERE label = '1'")
    assert ["the document has it on page 1"] == [why for _, why in found]


# ---- a message its file does not show as sent (PR #410)


@pytest.fixture(scope="module")
def draft(tmp_path_factory) -> tuple[Path, Path, Path]:
    tmp = tmp_path_factory.mktemp("draft")
    unsent = _message(4, A, B, "not yet", G.field("Status", "Draft"))
    chat = _chat("c1", "Dinner", (A, B), _message(1, A, B, "hi Ben"), unsent)
    meta = [
        ("DeviceInfoSelectedManufacturer", "Acme"),
        ("DeviceInfoSelectedDeviceName", "Phone 5"),
    ]
    pack = G.write_package(tmp / "p1.ufdr", G.report_xml({"Chat": [chat], "Call": []}, meta))
    return _audited(tmp, UfdrImporter, pack)


def test_a_draft_stored_as_one_has_none(draft, tmp_path) -> None:
    c = sqlite3.connect(draft[0])
    held = c.execute("SELECT direction, sender_account_id FROM messages WHERE body = 'not yet'")
    assert held.fetchall() == [("unknown", None)]
    c.close()
    assert _wrong(draft, tmp_path) == []


@pytest.mark.parametrize(
    ("why", "changes"),
    [
        (
            "its row says it was not sent (status Draft)",
            ("UPDATE messages SET direction = 'outgoing' WHERE body = 'not yet'",),
        ),
        (
            "it is stored with a sender or a direction",
            (f"UPDATE messages SET sender_account_id = {ANN} WHERE body = 'not yet'",),
        ),
        (
            "no field of its row says so",
            (
                "UPDATE source_coverage SET payload_json ="
                " replace(payload_json, '\"Draft\"', '\"Failed\"')"
                " WHERE payload_json LIKE '%\"Draft\"%'",
            ),
        ),
    ],
)
def test_a_draft_stored_as_something_else_is_named(draft, tmp_path, why, changes) -> None:
    found = _wrong(draft, tmp_path, *changes)
    assert any(why in detail for _, detail in found), found


# ---- a LEAPP output, whose tables name their columns each in its own way


def _lava(path: Path, kind: str = "fs") -> Path:
    lv = leapp.Lava(leapp="iLEAPP", input_type=kind)
    for k, mine, body in ((1, "0", "hi Ann"), (2, "1", "hi Ben")):
        lv.add(
            "sms",
            **{
                "Message Timestamp": f"2024-01-15T19:0{k}:00Z",
                "Read Timestamp": f"2024-01-15T19:2{k}:00Z",
                "From Me": mine,
                "Sender": "" if mine == "1" else B[0],
                "Chat Contact ID": B[0],
                "Message": body,
                "Chat Participants": B[0],
                "Service": "SMS",
                "Destination Caller ID": A[0],
                "Message Row ID": str(k),
                "Chat ID": "3",
            },
        )
    lv.add(
        "callHistory",
        **{
            "Starting Timestamp": "2024-01-15T20:00:00Z",
            "Ending Timestamp": "2024-01-15T20:00:42Z",
            "Service Provider": "com.apple.Telephony",
            "Call Type": "Phone Call",
            "Call Direction": "Incoming",
            "Phone Number": B[0],
            "Answered": "Yes",
            "Call Duration": "00:00:42",
        },
    )
    return lv.write_zip(path)


@pytest.fixture(scope="module")
def lava(tmp_path_factory) -> tuple[Path, Path, Path]:
    tmp = tmp_path_factory.mktemp("lava")
    return _audited(tmp, LeappImporter, _lava(tmp / "p1.zip"))


def test_a_leapp_output_imported_right_has_none(lava, tmp_path) -> None:
    assert _wrong(lava, tmp_path) == []


OF = "(SELECT id FROM accounts WHERE identifier = '{}')"
LAVA_FAULTS = {
    "the time it was read": (
        "its row says it was sent",
        "UPDATE messages SET ts_utc = '2024-01-15T19:21:00Z' WHERE body = 'hi Ann'",
    ),
    "the time the call ended": (
        "its row says the call began",
        "UPDATE calls SET ts_utc = '2024-01-15T20:00:42Z'",
    ),
    "sent by the phone": (
        f"its row names {B[0]}",
        f"UPDATE messages SET sender_account_id = {OF.format(A[0])} WHERE body = 'hi Ann'",
    ),
    "called by the one it went to": (
        "",
        "UPDATE calls SET to_account_id = from_account_id, from_account_id = NULL",
    ),
    "an answered call missed": (
        "its row says the call was answered",
        "UPDATE calls SET direction = 'missed'",
    ),
    "received by someone else": (
        f"its row names {B[0]}",
        f"UPDATE message_recipients SET account_id = {OF.format(A[0])} WHERE message_id ="
        " (SELECT id FROM messages WHERE body = 'hi Ben')",
    ),
    "sent by a part of the number": (
        f"its row names {B[0]}",
        f"UPDATE accounts SET identifier = '{B[0][2:]}' WHERE identifier = '{B[0]}'",
    ),
    "a report with a profile": (
        "the file's own words make it full_extraction",
        "UPDATE sources SET fidelity = 'curated_report' WHERE id = 'p1'",
    ),
}


@pytest.mark.parametrize("name", LAVA_FAULTS)
def test_a_value_stored_wrong_from_leapp_is_named(lava, tmp_path, name: str) -> None:
    why, change = LAVA_FAULTS[name]
    found = _wrong(lava, tmp_path, change)
    assert any(why in detail for _, detail in found), found


@pytest.mark.parametrize(
    "party, cell, whole",
    [
        ("+15550002222", "Ann Lee (+15550002222)", True),
        ("+15550002222", "+15550001111, +15550002222", True),
        ("15550002222", "15550002222@s.whatsapp.net", True),
        ("Ann Lee", "Ann Lee, Ben Roe", True),
        ("5550002222", "+15550002222", False),
        ("5550002222", "+1 5550002222", False),
        ("555-000-2222", "+1 (415) 555-000-2222", False),
        ("15550002222", "+15550002222", False),
        ("+1555000", "+1555000 2222", False),
        ("Annabel", "Annabella", False),
        ("roe@example.com", "ben.roe@example.com", False),
        ("ben.roe", "ben.roe@example.com", False),
        ("Ann", "Ann, Ben", False),
    ],
)
def test_a_cell_names_a_person_whole_or_not_at_all(party: str, cell: str, whole: bool) -> None:
    assert of.whole_in(party, cell) is whole


@pytest.mark.parametrize("kind", ["fs", "tar", "zip", "gz", "tgz", "itunes", "file"])
def test_what_a_run_was_made_on_says_how_whole_it_is(tmp_path, kind: str) -> None:
    """The tracer's own reading of each kind of run, and the importer's, which is stored: a run on
    one file is no extraction of a phone (LEAPP importer 0.4.8)."""
    path = _lava(tmp_path / "p1.zip", kind)
    case, other = _audited(tmp_path, LeappImporter, path), tmp_path / "changed"
    other.mkdir()
    assert _wrong(case, other) == []
    head = of.Head.of_leapp({"param_type": kind, "processing_status": "Complete"})
    assert (head.fidelity == "full_extraction") is (kind not in ("itunes", "file"))
    if kind == "file":
        full = "UPDATE sources SET fidelity = 'full_extraction', extraction_type = 'file_system'"
        found = _wrong(case, other, f"{full} WHERE id = 'p1'")
        assert len([x for x in found if "fidelity" in x[0] or "type" in x[0]]) == 2, found


def test_the_named_columns_of_a_row() -> None:
    row = {"date": "1705345260", "date_sent": "1705345200", "address": B[0], "type": "Received"}
    said = of.of_row("get_sms_mms", row, "incoming")
    assert (said.times, said.sender, said.to) == (("1705345260",), {B[0]}, None)
    row = {"starting_timestamp": "1", "ending_timestamp": "2", "phone_number": B[0]}
    said = of.of_row("callhistory", row, "outgoing")
    assert (said.times, said.sender, said.to) == (("1",), None, {B[0]})


@pytest.mark.parametrize(
    ("cells", "want"),
    [
        ({"type": "Draft"}, "type Draft"),
        ({"message_type": "Failed"}, "message_type Failed"),
        ({"status": "Not Sent"}, "status Not Sent"),
        ({"type": "Sent"}, ""),
        ({"body": "the draft is pending"}, ""),  # its words, and not what it says of itself
    ],
)
def test_what_a_row_says_of_a_message_that_was_not_sent(cells, want) -> None:
    assert of.of_row("get_sms_mms", cells, None).unsent == want
    assert of.of_row("get_calllog", cells, None).unsent == ""


def test_a_missed_call_in_a_call_log_was_received() -> None:
    row = {"call_date": "1", "partner": B[0], "type": "Missed <i ...></i>"}
    said = of.of_row("get_calllog", row, None)
    assert (said.sender, said.missed) == ({B[0]}, True)


def test_a_table_the_tracer_does_not_know_is_listed_beside_the_result(lava, tmp_path) -> None:
    """A clean trace never hides that a value was looked for in its row and in no field of it."""
    known = {"p1.zip": lava[1]}
    with tc.Tracer(lava[0], {"p1": known["p1.zip"]}, {"p1": NY}, None, lava[2], None) as t:
        rep = tc.Report()
        t.fields(set(t.recs), rep)
        assert tc.row_only_lines(rep) == []
        pk = t.pk["p1"].conn
        pk.close()
        db = next(t.work.glob("*.lava.db"))
        c = sqlite3.connect(db)
        c.execute("ALTER TABLE sms RENAME COLUMN message_timestamp TO zeit")
        c.execute("ALTER TABLE sms RENAME COLUMN sender TO von")
        c.execute("ALTER TABLE sms RENAME COLUMN chat_contact_id TO wer")
        c.commit()
        t.pk["p1"].conn = c
        t._rows.clear()
        rep = tc.Report()
        t.fields(set(t.recs), rep)
        assert rep.ok()
        tc.write(rep, tmp_path / "out")
    line = "p1 sms: 2 records (sender of 1, time of 2)"
    assert tc.row_only_lines(rep) == [line]
    assert f"## Held to its row only\n\n- {line}\n" in (tmp_path / "out/trace.md").read_text(
        "utf-8"
    )


@pytest.mark.parametrize(
    ("said", "want"),
    [
        (["Rule 1a: check time failed on 'x': late"], "contradicted"),
        (
            [
                "Rule 1b: msg:1 contradicts 'x' (labeled). Contradiction found, confirm to"
                " finalize: it counts once an expert or counsel accepts it."
            ],
            "unproven",
        ),
        (["Rule 3c': every core assumption passed its code checks against the"], "supported"),
        (
            [
                "Rule 3: every core assumption is covered, but the support rests on the AI"
                " reviewer, not an expert"
            ],
            "unproven",
        ),
        (["Rule 2: 'x' is not covered by a passing check"], "unproven"),
        ([], "unproven"),
    ],
)
def test_what_the_reasons_conclude(said: list[str], want: str) -> None:
    assert of.concluded(said) == want

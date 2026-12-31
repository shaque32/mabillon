"""What a UFDR record writes and Mabillon does not store is listed, and a message is marked
forwarded in every shape a package marks one (docs/ingest/ufdr.md)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core.ingest import ufdr_check
from core.ingest.ufdr import UfdrImporter
from eval.synthetic.ufdr import field, many, model, one, party, report_xml, ts_field, write_package
from tests.test_sides_table import _db

ME, JO, BEA = "+15550100001", "+15550100002", "+15550100003"
T = "2026-03-05T21:31:00.000-05:00"


def message(*extra: str, body: str = "bring it at nine") -> str:
    return model("InstantMessage", field("Source", "WhatsApp"), one("From", party(ME, None, True)),
                 many("To", [party(JO, "Jo", False)]), field("Body", body),
                 ts_field("TimeStamp", T), *extra)  # fmt: skip


def imported(path: Path, *messages: str, **other: list[str]) -> tuple[sqlite3.Connection, dict]:
    chat = model("Chat", field("Source", "WhatsApp"), field("Id", "c1"),
                 many("Participants", [party(ME, None, True), party(JO, "Jo", False)]),
                 many("Messages", messages, "InstantMessage"))  # fmt: skip
    package = write_package(path / "p.ufdr", report_xml({"Chat": [chat], **other}))
    conn = _db()
    UfdrImporter(source_id="s").import_source(package, conn)
    assert ufdr_check.run(package).shareable["differences"] == 0
    ((payload,),) = conn.execute("SELECT payload_json FROM source_coverage").fetchall()
    return conn, json.loads(payload)


def not_read(cov: dict, name: str) -> list[str]:
    return next(t["unknown_columns"] for t in cov["tables"] if t["name"] == name)


def extra(kind: str, *parts: str) -> str:
    return many("MessageExtraData", [model(kind, *parts)], "InstantMessageExtraData")


FORWARDED = {
    "Labels": '<multiField name="Labels" type="String"><value type="String">Forwarded</value>'
    "</multiField>",
    "Label": field("Label", "Forwarded"),
    "MessageLabel": extra("MessageLabel", field("Label", "Forwarded")),
    "ForwardedMessageData": extra("ForwardedMessageData", field("Label", None)),
    "with its sender": extra(
        "ForwardedMessageData", one("OriginalSender", party(BEA, "Bea", False))
    ),
}
NOT_FORWARDED = {
    "nothing": "",
    "Label": field("Label", "Edited"),
    "MessageLabel": extra("MessageLabel", field("Label", "System")),
    "ReplyMessageData": extra("ReplyMessageData", field("Label", "Reply")),
}


@pytest.mark.parametrize("shape", FORWARDED)
def test_every_shape_of_a_forward_marks_it(tmp_path: Path, shape: str) -> None:
    conn, cov = imported(tmp_path, message(FORWARDED[shape]))
    ((mid, forwarded, author),) = conn.execute(
        "SELECT id, forwarded, forwarded_from_raw FROM messages"
    ).fetchall()
    assert forwarded == 1
    assert cov["forwarded_records"]["forwarded"] == [mid]
    assert (BEA in (author or "")) == (shape == "with its sender")


@pytest.mark.parametrize("shape", NOT_FORWARDED)
def test_another_label_marks_no_forward(tmp_path: Path, shape: str) -> None:
    conn, cov = imported(tmp_path, message(NOT_FORWARDED[shape]))
    assert conn.execute("SELECT COUNT(*) FROM messages WHERE forwarded = 1").fetchone() == (0,)
    assert "forwarded_records" not in cov


NOTES = (
    field("Notes", "owes me"),
    '<multiField name="Notes" type="String"><value type="String">owes me</value></multiField>',
)


@pytest.mark.parametrize("notes", NOTES)
def test_words_not_stored_are_listed(tmp_path: Path, notes: str) -> None:
    words = field("Title", "Voice"), field("Transcript", "bring the bag"), field("URL", "")
    att = many("Attachments", [model("Attachment", field("Filename", "v.opus"), *words)])
    contact = model("Contact", field("Name", "Jo"), field("Source", "Phone"),
                    notes, field("Group", ""))  # fmt: skip
    conn, cov = imported(
        tmp_path, message(field("Subject", "Tonight"), att), message(field("Subject", "")),
        Contact=[contact],
    )  # fmt: skip
    assert not_read(cov, "Chat") == [
        "Subject", "Title (of an attachment)", "Transcript (of an attachment)"
    ]  # fmt: skip
    assert not_read(cov, "Contact") == ["Notes"]  # a field left blank holds nothing to list
    flags = next(t["flag_counts"] for t in cov["tables"] if t["name"] == "Chat")
    assert flags["subject_not_stored"] == flags["attachment_transcript_not_stored"] == 1


def test_more_field_names_than_are_listed_say_so(tmp_path: Path) -> None:
    from core.ingest.ufdr import MAX_FIELD_NAMES, MORE_FIELDS

    many_fields = [field(f"Odd{n}", "x") for n in range(MAX_FIELD_NAMES + 5)]
    _conn, cov = imported(tmp_path, message(*many_fields))
    names = not_read(cov, "Chat")
    assert len(names) == MAX_FIELD_NAMES + 1 and names[-1] == MORE_FIELDS

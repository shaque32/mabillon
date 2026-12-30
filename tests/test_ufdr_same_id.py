"""Two messages or calls under one record id: the second is left out only when it says nothing
the first does not (docs/ingest/ufdr.md)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core.ingest import ufdr_check
from core.ingest.coverage import summary
from core.ingest.ufdr import UfdrImporter
from eval.synthetic.ufdr import field, many, model, one, party, report_xml, ts_field, write_package
from tests.test_sides_table import _db

ME = ("+15550100001", None, True)
JO, BEA = ("+15550100002", "Jo", False), ("+15550100003", "Bea", False)
T, LATER = "2026-03-05T21:31:00.000-05:00", "2026-03-05T21:33:00.000-05:00"
SAME, OTHER = "same_id_as_an_earlier_record", "same_id_says_something_else"


def text(*extra: str, body: str | None = "at nine", ts: str | None = T, frm=ME, to=(JO,),
         source: str | None = "WhatsApp", mid: str = "m1",
         state: str = "Intact") -> str:  # fmt: skip
    parts = [
        field("Source", source) if source else "",
        one("From", party(*frm)) if frm else "",
        many("To", [party(*p) for p in to]) if to else "",
        field("Body", body) if body else "",
        ts_field("TimeStamp", ts) if ts else "",
    ]
    return model("InstantMessage", *parts, *extra, id=mid, deleted_state=state)


def call(*extra: str, ts: str | None = T, frm=JO, to=ME, length: str | None = "00:01:10",
         kind: str | None = "Incoming") -> str:  # fmt: skip
    return model("Call", field("Source", "Phone"), one("From", party(*frm)) if frm else "",
                 one("To", party(*to)) if to else "",
                 field("Duration", length) if length else "",
                 field("Type", kind) if kind else "", ts_field("TimeStamp", ts) if ts else "",
                 *extra, id="c1")  # fmt: skip


def picture(name: str) -> str:
    return many("Attachments", [model("Attachment", field("Filename", name))], "Attachment")


def imported(path: Path, loose: list[str], *held: str, calls: tuple[str, ...] = (),
             ) -> tuple[sqlite3.Connection, dict]:  # fmt: skip
    chat = model("Chat", field("Source", "WhatsApp"), field("Id", "c1"),
                 many("Participants", [party(*ME), party(*JO)]),
                 many("Messages", held, "InstantMessage"))  # fmt: skip
    records = {"Chat": [chat], "InstantMessage": loose, "Call": list(calls)}
    package = write_package(path / "p.ufdr", report_xml({k: v for k, v in records.items() if v}))
    conn = _db()
    UfdrImporter(source_id="s").import_source(package, conn)
    assert ufdr_check.run(package).shareable["differences"] == 0
    ((payload,),) = conn.execute("SELECT payload_json FROM source_coverage").fetchall()
    return conn, json.loads(payload)


def listed(cov: dict, table: str, key: str, reason: str) -> list[str]:
    tb = next(t for t in cov["tables"] if t["name"] == table)
    assert tb["rows_read"] == tb["rows_imported"] + sum(tb["rows_skipped"].values())
    return tb[key].get(reason, [])


SAYS_NO_MORE = {
    "the same twice": text(),
    "no words": text(body=None),
    "no time": text(ts=None),
    "no sender": text(frm=None),
    "no receiver": text(to=()),
    "no app": text(source=None),
}


@pytest.mark.parametrize("second", SAYS_NO_MORE)
def test_a_second_message_that_says_no_more_is_left_out(tmp_path: Path, second: str) -> None:
    conn, cov = imported(tmp_path, [SAYS_NO_MORE[second]], text())
    assert conn.execute("SELECT locator FROM messages").fetchall() == [("Chat[1]/Messages[1]",)]
    assert listed(cov, "InstantMessage", "skipped_locators", SAME) == ["InstantMessage[1]"]
    assert "numbered_copy_records" not in cov


SAYS_ANOTHER = {
    "words": text(body="at ten"),
    "sender": text(frm=BEA),
    "receiver": text(to=(BEA,)),
    "one more receiver": text(to=(JO, BEA)),
    "time": text(ts=LATER),
    "app": text(source="Signal"),
    "direction": text(field("Direction", "Incoming")),
    "record state": text(state="Deleted"),
    "picture": text(picture("b.jpg")),
    "forward mark": text(field("Label", "Forwarded")),
}


@pytest.mark.parametrize("second", SAYS_ANOTHER)
def test_a_second_message_that_says_something_else_is_kept_and_flagged(
    tmp_path: Path, second: str
) -> None:
    conn, cov = imported(tmp_path, [SAYS_ANOTHER[second]], text())
    got = {loc for (loc,) in conn.execute("SELECT locator FROM messages")}
    assert got == {"Chat[1]/Messages[1]", "InstantMessage[1]"}
    assert listed(cov, "InstantMessage", "flagged_locators", OTHER) == ["InstantMessage[1]"]
    assert set(cov["numbered_copy_records"]) == {
        "msg:s:Chat[1]/Messages[1]",
        "msg:s:InstantMessage[1]",
    }
    assert cov["counts"]["records_with_an_earlier_id_that_say_something_else"] == 1


CALLS_NO_MORE = {
    "the same twice": call(),
    "no length": call(length=None),
    "no caller": call(frm=None),
}
CALLS_ANOTHER = {
    "caller": call(frm=BEA),
    "time": call(ts=LATER),
    "length": call(length="00:02:00"),
    "answer": call(kind="Missed"),
    "a video call": call(field("VideoCall", "True")),
}


@pytest.mark.parametrize("second", CALLS_NO_MORE)
def test_a_second_call_that_says_no_more_is_left_out(tmp_path: Path, second: str) -> None:
    conn, cov = imported(tmp_path, [], calls=(call(), CALLS_NO_MORE[second]))
    assert conn.execute("SELECT locator FROM calls").fetchall() == [("Call[1]",)]
    assert listed(cov, "Call", "skipped_locators", SAME) == ["Call[2]"]


@pytest.mark.parametrize("second", CALLS_ANOTHER)
def test_a_second_call_that_says_something_else_is_kept_and_flagged(
    tmp_path: Path, second: str
) -> None:
    conn, cov = imported(tmp_path, [], calls=(call(), CALLS_ANOTHER[second]))
    assert conn.execute("SELECT count(*) FROM calls").fetchone() == (2,)
    assert listed(cov, "Call", "flagged_locators", OTHER) == ["Call[2]"]
    assert set(cov["numbered_copy_records"]) == {"call:s:Call[1]", "call:s:Call[2]"}


def test_a_call_with_a_messages_id_is_no_repeat_of_it(tmp_path: Path) -> None:
    conn, cov = imported(tmp_path, [], text(mid="c1"), calls=(call(),))
    assert conn.execute("SELECT count(*) FROM calls").fetchone() == (1,)
    assert listed(cov, "Call", "flagged_locators", OTHER) == ["Call[1]"]


def test_a_third_is_left_out_when_it_says_what_the_second_said(tmp_path: Path) -> None:
    other = text(body="at ten")
    conn, cov = imported(tmp_path, [other, other, text()], text())
    assert conn.execute("SELECT count(*) FROM messages").fetchone() == (2,)
    want = ["InstantMessage[2]", "InstantMessage[3]"]
    assert listed(cov, "InstantMessage", "skipped_locators", SAME) == want


def test_an_embedded_message_with_an_earlier_id_is_still_not_imported(tmp_path: Path) -> None:
    """An original carried in another message keeps its rule: the record itself is there."""
    carried = one("EmbeddedInstantMessage", text(body="another text"))
    conn, cov = imported(tmp_path, [], text(), text(carried, body="see this", mid="m2"))
    got = [b for (b,) in conn.execute("SELECT body FROM messages ORDER BY locator")]
    assert got == ["at nine", "see this"]
    assert cov["counts"]["embedded_messages_already_imported"] == 1


def test_the_page_says_why_both_were_kept(tmp_path: Path) -> None:
    conn, _cov = imported(tmp_path, [text(body="at ten")], text())
    item = next(i for i in summary(conn, "s").items if i.code == OTHER)
    assert item.level == "attention"
    assert "has the record id of an earlier message or call" in item.plain

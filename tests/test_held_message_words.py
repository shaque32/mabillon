"""What the page, the report and the citation tracer say of a message stored with no sender because
its file does not show it as sent, of a sent MMS that may leave out receivers, and of what an
import lists beside them. The words are restated here, not taken from the code."""

from __future__ import annotations

import html
import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.db import apply_schema
from core.ingest import coverage
from core.ingest.cellebrite_common import plain_state
from core.ingest.leapp import LeappImporter
from core.ingest.ufdr import UfdrImporter
from core.report.html import held_message_note
from eval.fidelity import import_lines
from eval.fidelity.read_words import PageReader
from eval.synthetic.leapp import Lava
from eval.synthetic.ufdr import field, many, model, one, party, report_xml, ts_field, write_package

OWNER, ALICE = "+19195550100", "+19195550111"
END = " No sender and no direction is stored for it."


def text(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", markup))


def traced(conn: sqlite3.Connection, mid: str) -> str:
    """The tracer's own words for the same record."""
    facts = SimpleNamespace(
        not_sent=import_lines.not_sent(conn), more_to=import_lines.more_receivers(conn)
    )
    reader, fact = SimpleNamespace(facts=facts), SimpleNamespace(id=mid)
    said = (PageReader.unsent(reader, fact), PageReader.more_to(reader, fact))
    return " ".join(x for x in said if x)


def listed(conn: sqlite3.Connection) -> list[str]:
    """The lines the report prints of what the import left out, each checked against the
    tracer's."""
    (summary,) = coverage.summaries(conn)
    ((payload,),) = conn.execute("SELECT payload_json FROM source_coverage").fetchall()
    mine = import_lines.lines(json.loads(payload))
    shown = [i.plain for i in summary.attention if i.code != "format_unverified"]
    assert not [x for x in mine if "cannot read" in x and "time zone" not in x]
    for line in shown:
        if "time zone" not in line:
            assert any(m.startswith(line.rstrip(".")) for m in mine), line
    return shown


def leapp(tmp_path: Path, lv: Lava) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    apply_schema(conn)
    LeappImporter(source_id="p").import_source(lv.write_zip(tmp_path / "out.zip"), conn)
    return conn


def ufdr(tmp_path: Path, *fields: str) -> sqlite3.Connection:
    msg = model(
        "InstantMessage",
        field("Source", "SMS"), field("Body", "ok"), *fields,
        ts_field("TimeStamp", "2026-03-05T21:31:00.000-05:00"),
        one("From", party(OWNER, None, True, "From")),
        many("To", [party(ALICE, None, False, "To")]),
        id="m1",
    )  # fmt: skip
    conn = sqlite3.connect(":memory:")
    apply_schema(conn)
    path = write_package(tmp_path / "p.ufdr", report_xml({"InstantMessage": [msg]}))
    UfdrImporter(source_id="p").import_source(path, conn)
    return conn


def only(conn: sqlite3.Connection) -> str:
    ((mid,),) = conn.execute("SELECT id FROM messages").fetchall()
    return mid


@pytest.mark.parametrize(
    ("fields", "says"),
    [
        ([("Status", "Unsent")], 'its Status is "Unsent"'),
        ([("Folder", "Drafts"), ("Status", "Unsent")],
         'its Folder is "Drafts" and its Status is "Unsent"'),
        ([("Status", "Failed: +19195550111")], "its Status is not one Mabillon reads as sent"),
    ],
)  # fmt: skip
def test_a_ufdr_message_not_shown_as_sent_says_what_its_file_says(tmp_path, fields, says) -> None:
    conn = ufdr(tmp_path, *(field(k, v) for k, v in fields))
    said = f"The file does not show this message as sent: {says}.{END}"
    assert text(held_message_note(conn, only(conn))) == said == traced(conn, only(conn))
    assert any("does not show it as sent" in x for x in listed(conn))
    ((payload,),) = conn.execute("SELECT payload_json FROM source_coverage").fetchall()
    held = json.loads(payload)["messages_not_shown_as_sent"]
    assert ALICE not in json.dumps(held)  # every bundle carries this list whole


def test_a_sent_message_has_no_such_line(tmp_path) -> None:
    conn = ufdr(tmp_path, field("Status", "Sent"))
    assert held_message_note(conn, only(conn)) == "" == traced(conn, only(conn))


def test_a_state_is_kept_only_when_it_names_no_one() -> None:
    assert plain_state("Not sent (2)") == "Not sent (2)" and plain_state("") == ""
    for v in ("Failed to a@b.org", "Pending 5550111", "x" * 61):
        assert plain_state(v) is None


IPHONE = {"Message Timestamp": "2024-02-01T15:06:00Z", "From Me": "1", "Message": "ok",
          "Chat ID": "3", "Chat Contact ID": ALICE, "Chat Participants": ALICE,
          "Message Row ID": "12", "Destination Caller ID": OWNER, "Message Sent": ""}  # fmt: skip


def test_an_iphone_message_with_an_empty_message_sent_says_so(tmp_path) -> None:
    lv = Lava()
    lv.add("sms", **IPHONE)
    conn = leapp(tmp_path, lv)
    said = "The file does not show this message as sent: its Message Sent is empty." + END
    assert text(held_message_note(conn, only(conn))) == said == traced(conn, only(conn))
    assert any("Message Sent column does not say it was sent" in x for x in listed(conn))


def test_a_sent_mms_says_it_may_have_gone_to_more_people(tmp_path) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("get_sms_mms_mms", **{"Date": "2024-02-01T15:06:00Z", "Direction": "Sent",
           "From Address": OWNER, "To Address": ALICE, "Body": "ok", "MSG ID": "1",
           "Thread ID": "2"})  # fmt: skip
    conn = leapp(tmp_path, lv)
    said = (
        "LEAPP may leave out some of the people an MMS went to, so this one may have gone to more"
        " people than it names."
    )
    assert text(held_message_note(conn, only(conn))) == said == traced(conn, only(conn))
    assert any("1 record is an MMS written on the phone" in x for x in listed(conn))


def test_a_module_that_stopped_is_named(tmp_path) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("get_sms_mms", **{"Date": "2024-02-01T15:06:00Z", "Type": "Draft", "Address": ALICE,
           "Body": "ok", "MSG ID": "1", "Thread ID": "2"})  # fmt: skip
    lv.modules = [{"module_name": "garmin", "artifact_name": "get_garmin_sync",
                   "module_status": "Error"}]  # fmt: skip
    conn = leapp(tmp_path, lv)
    (line,) = [x for x in listed(conn) if "did not finish" in x]
    assert line == (
        "LEAPP says 1 module did not finish: get_garmin_sync. Anything read there is missing here,"
        " and is not shown to be absent from the phone."
    )
    said = 'The file does not show this message as sent: its Type is "Draft".' + END
    assert text(held_message_note(conn, only(conn))) == said


def test_every_flag_an_importer_raises_has_words() -> None:
    raised = set()
    for name in ("leapp", "ufdr", "cellebrite_common", "axiom"):
        code = Path(coverage.__file__).with_name(f"{name}.py").read_text(encoding="utf-8")
        raised |= set(re.findall(r'\bflag\(\s*(?:tc, |table, )?"(\w+)"', code))
        raised |= set(re.findall(r'_not_shown_as_sent\(\s*c, "(\w+)"', code))
    assert len(raised) > 35
    missing = raised - set(coverage._FLAG_WORDS) - {"body_at_excel_cell_limit"}
    assert not missing
    traced = {*import_lines.FLAGGED, *import_lines.INFO_ONLY, "body_at_excel_cell_limit"}
    assert not raised - traced

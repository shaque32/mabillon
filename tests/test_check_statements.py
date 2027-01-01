"""What a check's words say of its records, read against the records (eval/fidelity).

Invented records only. Each sentence is one a check writes; each is tried true and then false.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from eval.fidelity.check_statements import Statements
from tests import test_untied_counts as untied

WINDOW = "window (2024-01-15 19:00:00 to 2024-01-15 20:00:00 UTC)"


@pytest.fixture
def checks(tmp_path: Path):
    path = tmp_path / "case.db"
    c = sqlite3.connect(path)
    c.executescript(
        """
        CREATE TABLE accounts (id TEXT, app TEXT, identifier TEXT, device_id TEXT);
        CREATE TABLE identity_links (account_id TEXT, status TEXT);
        CREATE TABLE stipulations (subject_id TEXT, status TEXT);
        INSERT INTO identity_links VALUES ('a3', 'confirmed'), ('a2', 'proposed');
        CREATE TABLE messages (id TEXT, sender_account_id TEXT, direction TEXT, ts_utc TEXT,
            deleted_flag INTEGER, body TEXT);
        CREATE TABLE message_recipients (message_id TEXT, account_id TEXT);
        CREATE TABLE calls (id TEXT, from_account_id TEXT, to_account_id TEXT, direction TEXT,
            ts_utc TEXT, duration_s INTEGER, deleted_flag INTEGER);
        INSERT INTO accounts VALUES ('a1', 'Signal', '+15550001111', NULL),
            ('a2', 'Signal', 'bo', NULL), ('a3', 'Viber', '15550001111', NULL);
        INSERT INTO messages VALUES
            ('msg:p:1', 'a1', 'incoming', '2024-01-15T19:10:00Z', 1, 'hi'),
            ('msg:p:2', NULL, 'incoming', '2024-01-15T19:20:00Z', 0, ''),
            ('msg:p:3', 'a2', 'outgoing', '2024-01-15T21:00:00Z', 0, char(65532));
        CREATE TABLE attachments (id TEXT, message_id TEXT);
        INSERT INTO attachments VALUES ('at1', 'msg:p:2');
        CREATE TABLE source_coverage (payload_json TEXT);
        INSERT INTO source_coverage VALUES ('{"numbered_copy_records": ["call:p:1", "msg:p:1"],
            "messages_that_may_have_more_receivers": ["msg:p:3"]}');
        INSERT INTO message_recipients VALUES ('msg:p:1', 'a2'), ('msg:p:2', 'a2'),
            ('msg:p:3', 'a1');
        INSERT INTO calls VALUES
            ('call:p:1', 'a1', NULL, 'incoming', '2024-01-15T19:30:00Z', NULL, 0),
            ('call:p:2', 'a1', 'a2', 'incoming', '2024-01-15T19:30:40Z', 60, 0),
            ('call:p:3', NULL, NULL, 'unknown', NULL, 5, 0),
            ('call:p:4', 'a1', 'a3', 'incoming', '2024-01-16T19:30:00Z', 9, 0);
        CREATE TABLE message_services (message_id TEXT, service TEXT, raw TEXT);
        CREATE TABLE call_kinds (call_id TEXT, kind TEXT, raw TEXT);
        INSERT INTO message_services VALUES ('msg:p:1', 'sms', 'SMS');
        INSERT INTO call_kinds VALUES ('call:p:1', 'video', 'FaceTime');
        """
    )
    c.commit()
    c.close()
    s = Statements(path)
    yield s
    s.close()


CITED = ["msg:p:1", "msg:p:2", "msg:p:3"]
BLANK = "name no sender or no receiver, so they may be among them"
NAMES = "which may write a party's number, so they may be contact between the two"

TWICE = (
    "may name one phone line twice, in two spellings, so who was on them is not known and any of"
    " them may be this call"
)
ONE_SIDE = "name only one side, so one may be the call described"
UNSAID = "with the words have no message service stored, so they may have gone by SMS or MMS"
STATED = (
    "are stored as SMS, and SMS and MMS can be written for each other, so they may have gone by MMS"
)
KIND = "in the window do not say their kind, so they may be the calls the claim rules out"
UNSENT = "have no recorded sender, so they may be among them"
ELSEWHERE = (
    "in the window are on a phone the claim does not name, and the two numbers are written so like"
    " each other that the check does not rule them out"
)
OTHERS = "are on a number confirmed as someone else's"
ALIKE = "written so like a party's number that the checks do not rule them out"
OPEN = "written so like a party's number that the checks hold them open"
OWN = (
    "on a party's own number (signal +15550001111), and the two parties' numbers are written so"
    " like each other that the checks do not rule them out"
)
SPELLED = (
    "with no usable time name viber 15550001111, which may write a party's phone number in a"
    " spelling the checks do not read as the same number, so one may be the call described"
)

COPY = (
    "listed by the import as a possible copy of another row, so the count may hold one call twice;"
    " an expert must decide which rows are the same call"
)
COPIED = (
    "listed by the import as a possible copy of another row (numbered as a copy by the extraction"
    " tool, or with the same direction, time and text as another)"
)
EMPTY = "have no words and no attachment stored, so they are not counted"
EMPTY_HERE = (
    "between them in the window have no words and no attachment stored, so they are not shown to be"
    " contact"
)
FEWER = (
    "are sent MMS whose source writes one receiver and may leave out others, so they may be among"
    " them"
)


@pytest.mark.parametrize(
    ("true", "false"),
    [
        (f"1 messages {BLANK}: msg:p:2.", f"2 messages {BLANK}: msg:p:2."),
        (f"1 messages {BLANK}: msg:p:2.", f"1 messages {BLANK}: msg:p:1."),
        (f"1 messages {BLANK}: msg:p:2.", f"1 messages {BLANK}: call:p:1."),
        (
            f"2 rows name signal +15550001111, {NAMES}: msg:p:1, call:p:1.",
            f"2 rows name signal +15550001111, viber 15550001111, {NAMES}: msg:p:1, call:p:1.",
        ),
        (
            "1 calls name neither side (none is stored), so any may be one: call:p:3.",
            "1 calls name neither side (none is stored), so any may be one: call:p:1.",
        ),
        (
            "12 calls name neither side, so any may be one: call:p:3 and 11 more.",
            "12 calls name neither side, so any may be one: call:p:3 and 17 more.",
        ),
        (
            f"1 calls {OTHERS} (viber 15550001111), {ALIKE}: call:p:4.",
            f"1 calls {OTHERS} (signal bo), {ALIKE}: call:p:2.",
        ),
        (
            "A call on a number confirmed as someone else's (viber 15550001111), written so like a"
            " party's number that the checks do not rule it out: call:p:4 at 2024-01-16 14:30:00"
            " EST, 9 s",
            "A call on a number confirmed as someone else's (signal bo), written so like a"
            " party's number that the checks do not rule it out: call:p:2 at 2024-01-15 14:30:40"
            " EST, 60 s",
        ),
        (
            "be the claim's call: call:p:2 at 2024-01-15 14:30:40 EST, 60 s",
            "be the claim's call: call:p:2 at 2024-01-15 14:30:40 EST, 61 s",
        ),
        (
            f"1 rows name every party the claim names, and also signal bo, {OPEN}: msg:p:1.",
            f"1 rows name every party the claim names, and also signal bo, {OPEN}: msg:p:2.",
        ),
        ("call:p:1 names only the other side; x", "call:p:2 names only the other side; x"),
        ("call:p:1 stores no receiver; x", "call:p:2 stores no receiver; x"),
        (
            "msg:p:1 on Signal was sent by signal +15550001111 (no name).",
            "msg:p:1 on Signal was sent by signal bo (no name).",
        ),
        ("msg:p:2 on Signal has no recorded sender.", "msg:p:1 on Signal has no recorded sender."),
        ("call:p:1 has no recorded length, so x", "call:p:2 has no recorded length, so x"),
        ("call:p:1 is logged 'incoming': x", "call:p:1 is logged 'outgoing': x"),
        (
            "Rows call:p:1 and call:p:2 are within 60 seconds of each other",
            "Rows call:p:1 and call:p:2 are within 30 seconds of each other",
        ),
        (
            "1 pairs of counted calls are within 60 seconds of each other (call:p:1 and call:p:2)",
            "2 pairs of counted calls are within 60 seconds of each other (call:p:1 and call:p:2)",
        ),
        (
            "Inside the window: msg:p:1 at 2024-01-15 14:10:00 EST (printed 17 (LEAPP UTC epoch)).",
            "Inside the window: msg:p:3 at 2024-01-15 16:00:00 EST (printed 17 (LEAPP UTC epoch)).",
        ),
        ("Outside the window: msg:p:3.", "Outside the window: msg:p:3; msg:p:1."),
        ("Found 2 inside the window: msg:p:1; msg:p:2.", "Found 3 inside the window: msg:p:1."),
        ("Counted 3; the claim says at least 2.", "Counted 4; the claim says at least 2."),
        (
            "1 of them carry the source's deletion flag.",
            "2 of them carry the source's deletion flag.",
        ),
        ("dev (signal +15550001111) sent 1 of them.", "dev (signal +15550001111) sent 2 of them."),
        # the lines that give one reason each (PR #372)
        *(
            (f"{line}: {ids}.", f"{line}: {wrong}.")
            for line, ids, wrong in (
                (f"2 calls in the window {TWICE}", "call:p:4 and 1 more", "call:p:4"),
                (f"1 calls in the window {TWICE}", "call:p:4", "call:p:2"),
                (f"1 calls {ONE_SIDE}", "call:p:1", "call:p:2"),
                (f"1 messages {UNSAID}", "msg:p:2", "msg:p:1"),
                (f"1 messages {STATED}", "msg:p:1", "msg:p:2"),
                (f"2 calls between them {KIND}", "call:p:2, call:p:3", "call:p:2, call:p:1"),
                ("1 matching calls have no usable time", "call:p:3", "call:p:2"),
                (f"1 messages between them {UNSENT}", "msg:p:2", "msg:p:3"),
                (f"2 calls between them {ELSEWHERE}", "call:p:1, call:p:2", "call:p:1"),
                (f"1 rows are {OWN}", "msg:p:3", "msg:p:2, msg:p:3"),
                (f"1 calls {SPELLED}", "call:p:4", "call:p:3"),
            )
        ),
        (
            "msg:p:2 on SMS has no message service stored, x",
            "msg:p:1 on SMS has no message service stored, x",
        ),
        (
            "msg:p:1 on SMS is stored as SMS, and SMS and MMS can be written for each other",
            "msg:p:1 on SMS is stored as MMS, and SMS and MMS can be written for each other",
        ),
        # what the import lists (PR #410)
        (
            f"1 of the matching calls is {COPY}: call:p:1.",
            f"1 of the matching calls is {COPY}: call:p:2.",
        ),
        (f"1 of the matching messages is {COPIED}", f"2 of the matching messages are {COPIED}"),
        (
            f"1 messages between them {EMPTY}: msg:p:3.",
            f"1 messages between them {EMPTY}: msg:p:1.",
        ),
        (f"1 messages {EMPTY_HERE}: msg:p:3.", f"1 messages {EMPTY_HERE}: msg:p:2."),
        (f"1 messages {FEWER}: msg:p:3.", f"1 messages {FEWER}: msg:p:2."),
        ("Counted 3; the claim says exactly 3.", "3 photos were found near them."),
    ],
)
def test_a_sentence_is_read_against_its_records(checks, true, false):
    checks.check("C1 x", true, WINDOW, CITED)
    assert checks.bad == [] and checks.read, true
    checks.check("C1 x", false, WINDOW, CITED)
    assert checks.bad, false


def test_the_line_on_a_number_in_another_form_is_read_word_for_word(tmp_path: Path) -> None:
    """Count 1.6.15: a message with no side, in the chat of a number that a party may write another
    way and that a confirmed link gives to someone. The older rule on a side left blank read its
    records and its number alone."""
    bare, mine, stranger = untied.HIS.removeprefix("+1"), untied.MINE, untied.SPARE
    other = (untied.LATER[0], untied.HIS, None, *untied.LATER[3:])
    rows = (*untied.texts((bare, mine), (None, None)), other)
    conn = untied.in_chat(untied.held(rows), "msg:p1:2", "msg:p1:9")
    given = {"person_ids": [untied.DIAZ], "account_ids": [f"a:p1:Viber:{bare}"]}
    r = untied.count(conn, "le", 1, **given)
    conn.commit()
    with sqlite3.connect(tmp_path / "case.db") as to:
        conn.backup(to)
    s = Statements(tmp_path / "case.db")

    def faults(detail: str) -> list[tuple[str, str]]:
        s.bad = []
        s.check("C1 x", detail, r.searched, list(r.record_ids))
        return s.bad

    assert faults(r.detail) == [] and s.read["records with a side missing"] == 1
    for true, untrue in (
        ("1 messages name no", "2 messages name no"),
        ("the two: msg:p1:2", "the two: msg:p1:1"),
        ("the two: msg:p1:2", "the two: msg:p1:77"),
        (f"a chat with viber {untied.HIS}", f"a chat with viber {stranger}"),
        (f"a chat with viber {untied.HIS}", f"a chat with viber {mine}"),
        (f"a chat with viber {untied.HIS}", f"a chat with telegram {untied.HIS}"),
        ("name no sender or no receiver", "name a sender and a receiver"),
        ("so they may be between", "so they are between"),
        ("may be a party's in another form", "is a party's"),
    ):
        assert true in r.detail
        assert faults(r.detail.replace(true, untrue)), untrue
    # the number of nobody's other account, and one that no confirmed link ties to anyone
    conn.execute("UPDATE accounts SET identifier = '2125550000' WHERE identifier = ?", (bare,))
    conn.commit()
    with sqlite3.connect(tmp_path / "alone.db") as to:
        conn.backup(to)
    s.close()
    s = Statements(tmp_path / "alone.db")
    assert any("no other account writes" in x[1] for x in faults(r.detail))
    s.tied.clear()
    assert any("is not confirmed as someone's" in x[1] for x in faults(r.detail))
    s.close()

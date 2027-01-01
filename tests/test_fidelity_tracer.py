"""The independent citation tracer (eval/fidelity/trace_citations.py) and its planted faults.

Everything here is invented for the test: a one-table LEAPP output, a two-message UFDR report,
a case database with only the tables the tracer reads, and pages written by hand in the markup
the screens use.
"""

from __future__ import annotations

import json
import sqlite3
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import pytest

from eval.fidelity import plant_faults
from eval.fidelity import trace_citations as tc
from eval.synthetic.ufdr import field, many, model, one, report_xml, write_package

ZONE = "America/New_York"
# 2024-01-15 19:14:03Z is 2:14:03 PM EST
TS = 1705346043


def _lava(path: Path, duration: int = 96) -> Path:
    # row 7 also gives a length: the tests below read it as a call's row too
    db = path.parent / "_lava_artifacts.db"
    c = sqlite3.connect(db)
    c.execute(
        "CREATE TABLE sms (message_timestamp INTEGER, message_direction TEXT, sender TEXT,"
        " message TEXT, message_row_id TEXT, duration TEXT)"
    )
    c.execute(
        "INSERT INTO sms VALUES (?, 'Incoming', '+15550001111', 'Hello there.', '7', ?)",
        (TS, str(duration)),
    )
    c.execute(
        "INSERT INTO sms VALUES (?, 'Outgoing', '+15550002222', 'On my way (soon).', '8', '')",
        (TS + 60,),
    )
    c.commit()
    c.close()
    with zipfile.ZipFile(path, "w") as z:
        z.write(db, "out/_lava_artifacts.db")
        z.writestr("out/_lava_data.lava", json.dumps({"modules": {"sms": "Messages"}}))
    return path


def _case(path: Path) -> Path:
    c = sqlite3.connect(path)
    c.executescript(
        "CREATE TABLE accounts (id TEXT, source_id TEXT, locator TEXT, identifier TEXT,"
        " display_name TEXT);"
        "CREATE TABLE sources (id TEXT, tool_name TEXT, tool_version TEXT);"
        "CREATE TABLE message_recipients (message_id TEXT, account_id TEXT);"
        "CREATE TABLE messages (id TEXT, source_id TEXT, locator TEXT, body TEXT, ts_utc TEXT,"
        " ts_raw TEXT, sender_account_id TEXT, direction TEXT);"
        "CREATE TABLE calls (id TEXT, source_id TEXT, locator TEXT, ts_utc TEXT, ts_raw TEXT,"
        " duration_s INTEGER, from_account_id TEXT, to_account_id TEXT, app TEXT,"
        " direction TEXT);"
        "CREATE TABLE contacts (id TEXT, source_id TEXT, locator TEXT, name TEXT,"
        " identifier TEXT);"
        "CREATE TABLE evidence_items (record_id TEXT);"
        "CREATE TABLE check_results (record_ids_json TEXT);"
        "CREATE TABLE threads (app TEXT);"
        "CREATE TABLE devices (label TEXT);"
        "INSERT INTO accounts VALUES ('acct:p1:Native Messages:+15550001111', 'p1',"
        " 'sms/message_row_id=7', '+15550001111', NULL);"
        "INSERT INTO threads VALUES ('Native Messages');"
        "INSERT INTO devices VALUES ('Device in p1.zip');"
        "INSERT INTO messages VALUES ('msg:p1:sms/message_row_id=7', 'p1',"
        " 'sms/message_row_id=7', 'Hello there.', '2024-01-15T19:14:03Z',"
        " '1705346043 (LEAPP UTC epoch)', 'acct:p1:Native Messages:+15550001111', 'incoming');"
        "INSERT INTO evidence_items VALUES ('msg:p1:sms/message_row_id=7');"
    )
    c.commit()
    c.close()
    return path


BUBBLE = (
    "<div class='item' id='ev:x|msg:p1:sms/message_row_id=7|h'>"
    "<div class='msg target'><div class='who2' title='incoming'><span class=\"q\">Native Messages "
    "+15550001111</span></div><div class='body'><span class=\"q\">Hello there.</span></div>"
    "<div class='t'><span class='lt' title='2024-01-15 14:14:03 EST (UTC-05:00)'>Jan 15, 2024, "
    "2:14:03 PM EST</span></div></div>"
    "<p><span class='ev-asx'>As exported:</span> UTC 2024-01-15T19:14:03Z, as printed "
    "<span class=\"q\">1705346043 (LEAPP UTC epoch)</span></p><p><span class='mono'>p1 "
    "sms/message_row_id=7 · msg:p1:sms/message_row_id=7</span></p></div>"
)
PAGE = (
    '<html><body><p>The claim: <span class="q">She wrote back at 2:14 p.m.</span></p>'
    f'{BUBBLE}<p>Searched <span class="q">p1.zip</span>.</p></body></html>'
)


@pytest.fixture
def tracer(tmp_path: Path):
    pkg = _lava(tmp_path / "p1.zip")
    case = _case(tmp_path / "case.db")
    claims = tmp_path / "claims.jsonl"
    claims.write_text(json.dumps({"text": "She wrote back at 2:14 p.m."}) + "\n")
    with tc.Tracer(case, {"p1": pkg}, {"p1": ZONE}, claims, None, None, word_for_word=False) as t:
        t._pages = {}
        yield t
    assert not t.work.exists()  # the LEAPP database copied out of the zip is removed


def _check(t: tc.Tracer, text: str) -> tc.Report:
    rep = tc.Report()
    t.check_page("p.html", text, rep)
    return rep


def _kinds(rep: tc.Report) -> set[str]:
    return {f.kind for f in rep.findings if f.kind in tc.MISMATCH}


def test_a_page_that_shows_the_source_as_it_is_traces_clean(tracer):
    rep = _check(tracer, PAGE)
    assert rep.ok(), rep.findings
    assert rep.counts["message bubbles"] == 1
    assert rep.counts["spans from source"] == 1  # the message
    assert rep.counts["spans from document"] == 1  # the claim
    assert rep.counts["spans from file name"] == 1
    # the app name beside the number is Mabillon's, and said so
    assert [f.shown for f in rep.findings if f.kind == tc.COMPOSED] == [
        "Native Messages +15550001111",
        "1705346043 (LEAPP UTC epoch)",
    ]


@pytest.mark.parametrize(
    ("before", "after", "kind"),
    [
        ("Hello there.</span></div>", "Hello thera.</span></div>", tc.UNTRACED),
        ("title='2024-01-15 14:14:03 EST", "title='2024-01-15 14:15:03 EST", tc.WRONG_TIME),
        ("title='incoming'", "title='outgoing'", tc.WRONG_VALUE),
        ("+15550001111</span></div>", "+15550009999</span></div>", tc.WRONG_VALUE),
        ("wrote back at 2:14", "wrote back at 2:41", tc.UNTRACED),
    ],
)
def test_a_changed_value_is_caught(tracer, before, after, kind):
    assert before in PAGE
    assert kind in _kinds(_check(tracer, PAGE.replace(before, after)))


def test_the_name_given_to_a_file_is_traced_whatever_the_files_are_called(tmp_path):
    pkg, case = _lava(tmp_path / "export.zip"), _case(tmp_path / "case.db")
    with tc.Tracer(case, {"p1": pkg}, {"p1": ZONE}, None, None, None, word_for_word=False) as t:
        t._pages = {}
        shown = '<p>messages on <span class="q">{}</span> from 9:00 to 10:00</p>'
        assert _kinds(_check(t, shown.format("p1"))) == set()
        assert _kinds(_check(t, shown.format("p9"))) == {tc.UNTRACED}


def test_a_message_shown_lower_case_is_named_as_such(tracer):
    page = PAGE.replace("<p>Searched", '<p><span class="q">hello there.</span> Searched')
    (f,) = [f for f in _check(tracer, page).findings if f.kind == tc.UNTRACED]
    assert "letter case changed" in f.detail


def test_a_cited_span_after_a_label_is_read_on_its_own(tracer):
    # a label's </span> right before a cited span hid that span from the tracer (independent
    # re-run, 2026-12-15): it was never checked or counted
    page = PAGE.replace(
        "<p>Searched",
        '<p><span class="lbl">Quoted:</span> <span class="q">Hello thera.</span> Searched',
    )
    assert tc.UNTRACED in _kinds(_check(tracer, page))
    page = PAGE.replace(
        "<p>Searched",
        '<p><span class="lbl">Quoted:</span> <span class="q">Hello there.</span> Searched',
    )
    assert _check(tracer, page).counts["spans from source"] == 2


def test_part_of_a_document_sentence_with_an_open_bracket_is_cut(tracer):
    page = PAGE.replace("She wrote back at 2:14 p.m.</span>", "She wrote (back at</span>")
    claims_text = "She wrote (back at 2:14 p.m.)"
    tracer.u.add("document", claims_text)
    tracer.u.freeze()
    assert tc.CUT in _kinds(_check(tracer, page))


def test_a_record_field_that_differs_from_its_row_is_caught(tracer, tmp_path):
    rep = tc.Report()
    tracer.fields({"msg:p1:sms/message_row_id=7"}, rep)
    assert rep.ok(), rep.findings
    tracer.recs["msg:p1:sms/message_row_id=7"].body = "Hello there!"
    rep = tc.Report()
    tracer.fields({"msg:p1:sms/message_row_id=7"}, rep)
    assert tc.WRONG_VALUE in _kinds(rep)


def test_every_planted_fault_kind_is_caught_on_the_fixture(tracer):
    tracer._pages = {"p.html": PAGE}
    base = plant_faults.mismatches(tracer, "p.html", PAGE, False)
    import random

    for name in ("quote_char", "bubble_minute", "direction"):
        planted = getattr(plant_faults, name)(PAGE, random.Random(1))  # noqa: S311
        assert planted is not None, name
        after = plant_faults.mismatches(tracer, "p.html", planted[0], False)
        assert after - base, name


# The screen's Timeline row (ui/timeline_rows.py, since #291) and its "Exported values" fold
TL_MSG = (
    "<li><span class='lt' title='2024-01-15 14:14:03 EST (UTC-05:00)'>Jan 15, 2024, 2:14:03 PM "
    "EST</span>: <span class='d-ok'>inside the stated time</span><br>&ldquo;<span class=\"q\">"
    "Hello there.</span>&rdquo; <span class='meta'><a href='/selection/context?id=msg%3Ap1%3A"
    "sms%2Fmessage_row_id%3D7' title='Open this message in its conversation'><span class=\"q\">"
    "p1.zip</span>, at <span class='mono'>sms/message_row_id=7</span></a></span></li>"
)
EXPORTED = (
    '<li>2024-01-15 14:14:03 EST (stored as 2024-01-15 19:14:03 UTC), printed <span class="q">'
    "1705346043 (LEAPP UTC epoch)</span> <span class='mono'><span class=\"q\">p1.zip</span> "
    "sms/message_row_id=7 · msg:p1:sms/message_row_id=7</span></li>"
)
TL_CALL = (
    "<li><span class='lt' title='2024-01-15 14:14:03 EST (UTC-05:00)'>Jan 15, 2024, 2:14:03 PM "
    "EST</span>: <span class='d-ok'>inside the stated time</span><br><span class=\"q\">Incoming "
    "call from +15550001111 to unknown, 1 min 36 s</span> <span class='meta'><span class=\"q\">"
    "p1.zip</span>, at <span class='mono'>sms/message_row_id=7</span></span></li>"
)


def _timeline(rows: str) -> str:
    return f"<html><body><ul>{rows}</ul></body></html>"


def _as_call(tracer, duration_s: int) -> None:
    # a call record on the fixture's row (its time and number), as the case would hold one
    rec = tc.Rec(
        "call:p1:sms/message_row_id=7", "p1", "sms/message_row_id=7", "call", None,
        "2024-01-15T19:14:03Z", None, duration_s, ["+15550001111", ""],
    )  # fmt: skip
    tracer.recs[rec.id] = rec
    tracer.by_locator[("p1", rec.locator)] = rec


def test_a_timeline_row_and_its_exported_values_trace_clean(tracer):
    # the screen's Timeline rows were read by no check after #291 (tracer re-run after #300)
    rep = _check(tracer, _timeline(TL_MSG + EXPORTED))
    assert not _kinds(rep), rep.findings
    assert rep.counts["timeline rows"] == 1
    assert rep.counts["UTC times shown"] == 1
    assert rep.counts["raw times shown"] == 1


@pytest.mark.parametrize(
    ("page", "before", "after", "kind"),
    [
        (TL_MSG, "title='2024-01-15 14:14:03", "title='2024-01-15 14:15:03", tc.WRONG_TIME),
        (TL_MSG, "2:14:03 PM", "2:15:03 PM", tc.WRONG_TIME),
        (TL_MSG, "Hello there.</span>&rdquo;", "Hello thera.</span>&rdquo;", tc.WRONG_VALUE),
        (TL_MSG, "row_id=7</span></a>", "row_id=9</span></a>", tc.WRONG_VALUE),
        (TL_MSG, "%3D7'", "%3D9'", tc.NO_ROW),
        (EXPORTED, "19:14:03 UTC", "19:15:03 UTC", tc.WRONG_TIME),
        (EXPORTED, "2024-01-15 14:14:03 EST", "2024-01-15 14:15:03 EST", tc.WRONG_TIME),
        (EXPORTED, "1705346043 (", "1705346044 (", tc.WRONG_VALUE),
    ],
)
def test_a_changed_timeline_value_is_caught(tracer, page, before, after, kind):
    assert before in page
    assert kind in _kinds(_check(tracer, _timeline(page.replace(before, after))))


def test_a_timeline_call_line_gives_its_records_length_and_parties(tracer):
    _as_call(tracer, 96)
    tracer.u.add("source", "96")
    tracer.u.freeze()
    rep = _check(tracer, _timeline(TL_CALL))
    assert not _kinds(rep), rep.findings
    # the length in reading words is the record's seconds; the line is Mabillon's words
    # around source values
    (f,) = [f for f in rep.findings if f.shown.startswith("Incoming call")]
    assert f.kind == tc.COMPOSED
    for before, after in (("1 min 36 s", "1 min 37 s"), ("+15550001111", "+15550009999")):
        rep = _check(tracer, _timeline(TL_CALL.replace(before, after)))
        assert tc.WRONG_VALUE in _kinds(rep), before
    _as_call(tracer, None)
    given, twice = (
        _timeline(TL_CALL.replace("1 min 36 s", x))
        for x in ("duration not given", "two different lengths")
    )
    assert tc.WRONG_VALUE not in _kinds(_check(tracer, given))
    assert tc.WRONG_VALUE in _kinds(_check(tracer, twice))
    stored = _timeline(TL_CALL.replace("1 min 36 s", "duration unknown"))
    assert tc.WRONG_VALUE not in _kinds(_check(tracer, stored))
    # a record the import lists as writing two lengths says so, and nothing else
    tracer.recs["call:p1:sms/message_row_id=7"].two_lengths = True
    assert tc.WRONG_VALUE not in _kinds(_check(tracer, twice))
    assert tc.WRONG_VALUE in _kinds(_check(tracer, given))
    _as_call(tracer, 0)
    assert tc.WRONG_VALUE in _kinds(_check(tracer, twice))


@pytest.mark.parametrize(
    ("words", "seconds"),
    [(", 96 s", 96), (", 1 min 36 s", 96), (", 2 min", 120), (", 1 h 4 min", 3840),
     (", 1 h 0 min 5 s", 3605), (", 1 h 5 s", 3605)],
)  # fmt: skip
def test_a_length_in_reading_words_reads_as_seconds(words, seconds):
    m = tc._READ_LENGTH.search(f"Outgoing call from A to B{words}")
    assert m is not None and tc.reading_seconds(m.group(0)) == seconds


UFDR = """<?xml version="1.0" encoding="utf-8"?>
<project xmlns="http://pa.cellebrite.com/report/2.0"><decodedData>
<modelType type="Chat"><model type="Chat" id="c1">
  <field name="Source"><value type="String">WhatsApp</value></field>
  <multiModelField name="Participants">
    <model type="Party"><field name="Identifier"><value>111@s.whatsapp.net</value></field>
      <field name="Name"><value>Ann</value></field></model>
    <model type="Party"><field name="Identifier"><value>222@s.whatsapp.net</value></field>
      <field name="Name"><value>Bo</value></field></model>
  </multiModelField>
  <multiModelField name="Messages">
    <model type="InstantMessage"><modelField name="From">
      <model type="Party"><field name="Identifier"><value>111@s.whatsapp.net</value></field>
        <field name="Role"><value>From</value></field>
        <field name="IsPhoneOwner"><value>True</value></field></model></modelField>
      <field name="Body"><value>First.</value></field>
      <field name="TimeStamp"><value>2023-04-28T15:50:04.887+00:00</value></field></model>
    <model type="InstantMessage"><modelField name="From">
      <model type="Party"><field name="Identifier"><value>222@s.whatsapp.net</value></field>
        <field name="Role"><value>From</value></field></model></modelField>
      <multiModelField name="To">
      <model type="Party"><field name="Identifier"><value>phone-owner</value></field>
        <field name="Role"><value>To</value></field>
        <field name="IsPhoneOwner"><value>True</value></field></model></multiModelField>
      <field name="Body"><value>Second.</value></field>
      <field name="TimeStamp"><value>2023-04-28T15:51:00+00:00</value></field></model>
  </multiModelField>
</model></modelType></decodedData></project>"""


def test_a_ufdr_chat_message_is_a_row_of_its_own_with_its_chats_parties(tmp_path):
    pkg = tmp_path / "p.ufdr"
    with zipfile.ZipFile(pkg, "w") as z:
        z.writestr("report.xml", UFDR)
    u = tc.Ufdr(pkg, tmp_path)
    assert u.manifest_texts == ["Chat"]
    rows = {r.where: r for r in u.all_rows("Chat")}
    assert set(rows) == {"Chat[1]", "Chat[1]/Messages[1]", "Chat[1]/Messages[2]"}
    second = rows["Chat[1]/Messages[2]"]
    # its own time and text only, not its chat's other message's
    assert second.texts().count("First.") == 0
    assert [t.second for _k, t in second.times()] == [0]
    assert "111@s.whatsapp.net" in second.texts()  # whom it went to: the chat's participants
    # the owner is a To party: a party without the IsPhoneOwner field is read on its own
    assert tc._direction(second) == "incoming"
    assert tc._direction(rows["Chat[1]/Messages[1]"]) == "outgoing"
    (row,) = u.rows("Chat[1]/Messages[2]")
    assert row.cells == second.cells


def test_a_time_column_before_2000_reads_as_epoch_seconds_and_no_other_column_does():
    # v5's GroupMe row 146 holds timestamp 64092211, shown faithfully as 1972-01-12 19:23:31 UTC;
    # the tracer read no time from it and called the shown time wrong
    row = tc.Row("groupmemessages rowid 146", {"timestamp": "64092211", "chat_id": "64092211"})
    assert [(k, t.isoformat()) for k, t in row.times()] == [
        ("timestamp", "1972-01-12T19:23:31+00:00")
    ]


REC_CALL = (
    "<table class='recs'><tr><td class='d'>Jan 15, 2024</td><td class='t'><span class='lt' "
    "title='2024-01-15 14:14:03 EST (UTC-05:00)'>2:14:03 PM EST</span></td><td class='what'>"
    '<span class="q">incoming unknown call from +15550001111 to unknown, duration 96 s</span>'
    "</td><td class='src'><span class='mono'>sms/message_row_id=7</span></td></tr></table>"
)


def test_a_call_row_in_a_claims_record_table_is_checked_by_its_locator(tracer):
    # a call's row opens no conversation, so the table check skipped it (re-run after #300)
    _as_call(tracer, 96)
    tracer.u.add("source", "96")
    tracer.u.freeze()
    rep = _check(tracer, _timeline(REC_CALL))
    assert not _kinds(rep), rep.findings
    assert rep.counts["record table rows"] == 1
    for before, after, kind in (
        ("14:14:03 EST", "14:15:03 EST", tc.WRONG_TIME),
        ("duration 96 s", "duration 97 s", tc.WRONG_VALUE),
        ("from +15550001111", "from +15550009999", tc.WRONG_VALUE),
    ):
        assert kind in _kinds(_check(tracer, _timeline(REC_CALL.replace(before, after)))), before


# ---- Grok round 1 on #320: rows the screen writes for a record with no usable time or a phone
# with no known zone, and call rows in record tables the locator alone does not name. The
# Timeline rows are the product's own markup (ui.timeline_rows.compared_line).


def _screen_line(
    what: str = "Hello there.",
    ts: datetime | None = datetime(2024, 1, 15, 19, 14, 3, tzinfo=UTC),
    raw: str | None = "1705346043 (LEAPP UTC epoch)",
    tz: str | None = ZONE,
    noted: bool = False,
) -> str:
    from core.timeline.check import Compared
    from core.timeline.records import Record
    from ui import records as screen_records
    from ui.timeline_rows import compared_line

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE sources (id TEXT, file_name TEXT, kind TEXT, imported_at_utc TEXT)")
    conn.execute("INSERT INTO sources VALUES ('p1', 'p1.zip', 'leapp', '2026-12-01T00:00:00Z')")
    r = Record(
        "msg:p1:sms/message_row_id=7", "message", "p1", "sms/message_row_id=7",
        "Native Messages", None, None, what, ts, raw, 0, tz,
    )  # fmt: skip
    status = "no_time" if ts is None else "no_zone" if tz is None else "inside"
    c = Compared(r, status, 0 if status == "inside" else None, tz)  # type: ignore[arg-type]
    return compared_line(c, screen_records.Sources(conn), noted)


@pytest.mark.parametrize(
    "kw",
    [{}, {"tz": None}, {"ts": None}, {"noted": True}, {"noted": True, "raw": "1705346043"}],
    ids=["zone", "no zone", "no usable time", "printed shown", "bare epoch shown"],
)
def test_every_kind_of_screen_timeline_row_is_read(tracer, kw):
    line = _screen_line(**kw)
    rep = _check(tracer, _timeline(line))
    assert not _kinds(rep), (line, rep.findings)
    assert rep.counts["timeline rows"] == 1, line
    # another message's real words in the row: caught on every kind of row
    swapped = _screen_line(what="On my way (soon).", **kw)
    assert tc.WRONG_VALUE in _kinds(_check(tracer, _timeline(swapped))), swapped


@pytest.mark.parametrize(
    ("kw", "kind"),
    [
        ({"ts": datetime(2024, 1, 15, 19, 15, 3, tzinfo=UTC)}, tc.WRONG_TIME),
        ({"ts": datetime(2024, 1, 15, 19, 15, 3, tzinfo=UTC), "tz": None}, tc.WRONG_TIME),
        ({"ts": None, "raw": "1705346044 (LEAPP UTC epoch)"}, tc.WRONG_VALUE),
        ({"noted": True, "raw": "1705346044 (LEAPP UTC epoch)"}, tc.WRONG_VALUE),
        ({"noted": True, "raw": "1705346042.5"}, tc.WRONG_VALUE),
    ],
    ids=[
        "moved time",
        "moved time, no zone",
        "printed, no usable time",
        "printed shown",
        "bare epoch shown",
    ],
)
def test_a_wrong_value_on_any_kind_of_screen_timeline_row_is_caught(tracer, kw, kind):
    assert kind in _kinds(_check(tracer, _timeline(_screen_line(**kw))))


def test_the_note_beside_a_bare_epoch_is_read_in_every_place_a_raw_time_is_shown(tracer):
    q = '<span class="q">{}</span> (UTC epoch seconds)'
    rid = "msg:p1:sms/message_row_id=7"
    shown = (
        "<li>2024-01-15 14:14:03 EST (stored as 2024-01-15 19:14:03 UTC), printed {}"
        f" <span class='mono'>sms/message_row_id=7 · {rid}</span></li>",
        f"<tr id='ev:1'><td>UTC 2024-01-15T19:14:03Z, as printed {{}}</td>"
        f"<td class='mono'>p1.zip<br>{rid}</td></tr>",
        "<li>2024-01-15 14:14:03 EST, printed {}: inside"
        f" <span class='meta'>x · {rid}</span></li>",
    )
    for line in shown:
        for raw, wrong in (("1705346043", False), ("1705346044", True)):
            rep = _check(tracer, f"<html><body>{line.format(q.format(raw))}</body></html>")
            assert rep.counts["raw times shown"] == 1, line
            assert (tc.WRONG_VALUE in _kinds(rep)) == wrong, (line, rep.findings)
            assert wrong or not _kinds(rep), (line, rep.findings)


def test_a_timeline_record_line_no_pattern_reads_fails(tracer):
    line = _screen_line().replace("<br>", "<br/>")  # a markup change the tracer does not know
    rep = _check(tracer, _timeline(line))
    assert any("no check reads" in f.detail for f in rep.findings if f.kind == tc.UNTRACED)


def _second_phone_call(tracer, tmp_path: Path, duration_s: int) -> None:
    # a second phone with a record at the same locator (its own call, another length)
    (tmp_path / "p2").mkdir()
    tracer.pk["p2"] = tc.Lava(_lava(tmp_path / "p2" / "p2.zip", duration_s), tracer.work)
    tracer.by_file["p2.zip"] = "p2"
    rec = tc.Rec(
        "call:p2:sms/message_row_id=7", "p2", "sms/message_row_id=7", "call", None,
        "2024-01-15T19:14:03Z", None, duration_s, ["+15550001111", ""],
    )  # fmt: skip
    tracer.recs[rec.id] = rec
    tracer.by_locator[("p2", rec.locator)] = rec
    tracer.u.add("file name", "p2.zip")


def test_a_call_row_whose_locator_two_phones_share_is_read_on_the_phone_the_page_names(
    tracer, tmp_path
):
    # round 1: a shared locator was skipped; round 2: matching either phone let the other
    # phone's values pass. A cell names no file when the table's rows are all from one file,
    # and the note above the table names that file (ui/records.py Shared.words)
    _as_call(tracer, 96)
    _second_phone_call(tracer, tmp_path, 30)
    tracer.u.add("source", "96")
    tracer.u.add("source", "30")
    tracer.u.freeze()
    note = "<p class='muted cited-note'>Observed records in <span class=\"q\">{f}</span>.</p>"
    p1 = note.format(f="p1.zip")
    assert not _kinds(_check(tracer, _timeline(p1 + REC_CALL)))
    # p2's length on p1's row: caught once the page names p1, not matched to p2
    assert tc.WRONG_VALUE in _kinds(
        _check(tracer, _timeline(p1 + REC_CALL.replace("duration 96 s", "duration 30 s")))
    )
    # p2's own row under a note naming p2 reads clean against p2
    assert not _kinds(
        _check(
            tracer,
            _timeline(note.format(f="p2.zip") + REC_CALL.replace("duration 96 s", "duration 30 s")),
        )
    )
    # no file in the cell or above the table: the row cannot be tied to one phone
    rep = _check(tracer, _timeline(REC_CALL))
    assert any("two phones share" in f.detail for f in rep.findings), rep.findings
    # a note above an earlier table does not name this one's phone
    rep = _check(tracer, _timeline(p1 + "<table class='recs'></table>" + REC_CALL))
    assert any("two phones share" in f.detail for f in rep.findings), rep.findings


def test_a_call_row_whose_place_names_its_file_is_read_in_that_file(tracer, tmp_path):
    _as_call(tracer, 96)
    _second_phone_call(tracer, tmp_path, 30)
    tracer.u.add("source", "96")
    tracer.u.add("source", "30")
    tracer.u.freeze()
    cell = "<td class='src'><span class='mono'>sms/message_row_id=7</span></td>"
    multi = REC_CALL.replace(
        cell,
        "<td class='src'><span class=\"q\">p2.zip</span>, at <span class='mono'>"
        "sms/message_row_id=7</span></td>",
    )
    # the row names p2's file, so p1's call (96 s) does not count for it
    assert tc.WRONG_VALUE in _kinds(_check(tracer, _timeline(multi)))
    rep = _check(tracer, _timeline(multi.replace("duration 96 s", "duration 30 s")))
    assert not _kinds(rep), rep.findings
    moved = multi.replace("duration 96 s", "duration 30 s").replace("14:14:03 EST", "14:15:03 EST")
    assert tc.WRONG_TIME in _kinds(_check(tracer, _timeline(moved)))


def test_a_record_table_row_whose_place_no_check_reads_fails(tracer):
    excel = REC_CALL.replace(
        "<span class='mono'>sms/message_row_id=7</span>", "Calls sheet, Excel row 12"
    )
    assert tc.UNTRACED in _kinds(_check(tracer, _timeline(excel)))


@pytest.mark.parametrize(
    ("column", "read"),
    [("timestamp", True), ("date_sent", True), ("timezone", False), ("duration_time", False)],
)
def test_only_a_time_column_reads_early_epoch_seconds(column, read):
    assert bool(tc.Row("t rowid 1", {column: "64092211"}).times()) is read


def test_the_planter_has_faults_for_timeline_rows(tracer):
    import random

    _as_call(tracer, 96)
    page = _timeline(TL_CALL + TL_MSG)
    tracer._pages = {"p.html": page}
    tracer.u.add("source", "96")
    tracer.u.freeze()
    base = plant_faults.mismatches(tracer, "p.html", page, False)
    for name in ("tl_length", "tl_place", "tl_party"):
        planted = getattr(plant_faults, name)(page, random.Random(1))  # noqa: S311
        assert planted is not None, name
        assert plant_faults.mismatches(tracer, "p.html", planted[0], False) - base, name
    noted = _timeline(_screen_line(noted=True))
    planted = plant_faults.tl_printed(noted, random.Random(1))  # noqa: S311
    assert planted is not None
    assert plant_faults.mismatches(tracer, "p.html", planted[0], False) - plant_faults.mismatches(
        tracer, "p.html", noted, False
    )


def test_a_call_length_is_read_against_its_original_row_not_only_its_stored_value(tracer):
    # a call no claim cites gets no field check: a stored length its row does not hold, shown
    # as stored, passed (independent re-run after #300)
    _as_call(tracer, 97)
    tracer.u.add("source", "97")
    tracer.u.freeze()
    rep = _check(tracer, _timeline(TL_CALL.replace("1 min 36 s", "1 min 37 s")))
    assert any("original row does not hold" in f.detail for f in rep.findings), rep.findings
    _as_call(tracer, 96)
    assert not _kinds(_check(tracer, _timeline(TL_CALL)))


def test_a_call_bubble_is_read_against_its_call_row_not_a_message_row_at_its_second(tracer):
    # a chat app keeps a message row for a call at the call's second, with the other
    # direction (A13 Wickr, claim D013): a flipped call direction must not pass on that row
    t = datetime.fromtimestamp(TS + 3600, UTC)
    tracer.at_time[t] += [
        ("p1", tc.Row("Chat[1]/Messages[15]", {"Direction": "Outgoing", "From": "+15550003333"})),
        ("p1", tc.Row("Call[6]", {"Direction": "Incoming", "Parties": "+15550003333",
                                  "Duration": "00:01:53"})),
    ]  # fmt: skip
    bubble = (
        "<div class='msg'><div class='who2' title='incoming'>+15550003333</div>"
        "<div class='body'><span class=\"q\">[call] incoming call from +15550003333, duration"
        " 113 s</span></div><div class='t'><span class='lt' title='2024-01-15 15:14:03 EST"
        " (UTC-05:00)'>Jan 15, 2024, 3:14:03 PM EST</span></div></div>"
    )
    assert tc.WRONG_VALUE not in _kinds(_check(tracer, f"<html><body>{bubble}</body></html>"))
    flipped = bubble.replace("title='incoming'", "title='outgoing'")
    rep = _check(tracer, f"<html><body>{flipped}</body></html>")
    assert any("other direction" in f.detail for f in rep.findings), rep.findings


def test_a_printed_value_must_be_the_cell_its_time_was_read_from(tracer):
    # another cell of the same row (a read time a second later, v5 V121) passed as the record's
    # printed value; row 7's length cell stands in for it here
    assert not _kinds(_check(tracer, _timeline(EXPORTED)))
    other = EXPORTED.replace("1705346043 (LEAPP UTC epoch)", "96")
    rep = _check(tracer, _timeline(other))
    assert any("not the one its time was read from" in f.detail for f in rep.findings), rep.findings


def test_an_app_shown_on_one_card_only_is_read_against_its_stored_app(tracer):
    # the app check compared cards with each other only: a table shown on one card had none to
    # disagree with (v5 V136)
    tracer.recs["msg:p1:sms/message_row_id=7"].app = "Native Messages"
    card = (
        '<p class=\'ev-rec\'><span class="q">+15550001111</span> in <span class="q">{app}'
        "</span> · <span class=\"q\">p1.zip</span>, at <span class='mono'>sms/message_row_id=7"
        "</span></p>"
    )
    for app, wrong in (("Native Messages", False), ("Telegram", True)):
        tracer.labels.clear()
        tracer.app_cards.clear()
        tracer.app_labels("p.html", card.format(app=app))
        rep = tc.Report()
        tracer.app_report(rep)
        assert any("is stored as" in f.detail for f in rep.findings) is wrong, rep.findings


def test_a_record_table_row_with_an_empty_place_and_a_time_is_reported(tracer):
    # an empty place cell is a cited id the case does not hold; a time on such a row is one no
    # check reads (Grok round 2 note)
    row = REC_CALL.replace("<span class='mono'>sms/message_row_id=7</span>", "")
    rep = _check(tracer, _timeline(row))
    assert any("no check reads" in f.detail for f in rep.findings), rep.findings
    assert rep.counts["record table rows with no place"] == 1


def test_an_app_card_is_read_against_its_own_phones_stored_app(tracer, tmp_path):
    # two phones at one locator pooled their stored apps (Grok round 2)
    _second_phone_call(tracer, tmp_path, 30)
    tracer.recs["msg:p1:sms/message_row_id=7"].app = "Native Messages"
    tracer.recs["call:p2:sms/message_row_id=7"].app = "Telegram"
    card = (
        '<p class=\'ev-rec\'><span class="q">+15550001111</span> in <span class="q">{app}'
        "</span> · <span class=\"q\">{f}</span>, at <span class='mono'>sms/message_row_id=7"
        "</span></p>"
    )

    def details(app: str, f: str) -> list[str]:
        tracer.labels.clear()
        tracer.app_cards.clear()
        tracer.app_labels("p.html", card.format(app=app, f=f))
        rep = tc.Report()
        tracer.app_report(rep)
        return [x.detail for x in rep.findings]

    assert not any("stored as" in d for d in details("Native Messages", "p1.zip"))
    assert any("stored as" in d for d in details("Telegram", "p1.zip"))
    assert not any("stored as" in d for d in details("Telegram", "p2.zip"))
    assert any("two phones share" in d for d in details("Telegram", "unnamed.zip"))


def test_a_printed_value_for_a_record_that_stores_none_is_reported(tracer):
    tracer.recs["msg:p1:sms/message_row_id=7"].ts_raw = None
    rep = _check(tracer, _timeline(EXPORTED))
    assert any("stores none" in f.detail for f in rep.findings), rep.findings


def test_a_call_bubble_whose_row_cannot_be_told_apart_is_reported(tracer):
    # no row holds the length as a cell and no locator names a call table: the direction could
    # be any row's, so the bubble fails closed (Grok round 2)
    t = datetime.fromtimestamp(TS + 7200, UTC)
    tracer.at_time[t] += [
        ("p1", tc.Row("Chat[1]/Messages[15]", {"Direction": "Outgoing", "From": "+15550004444"})),
        ("p1", tc.Row("Phone/6", {"Direction": "Incoming", "Parties": "+15550004444"})),
    ]  # fmt: skip
    bubble = (
        "<div class='msg'><div class='who2' title='incoming'>+15550004444</div>"
        "<div class='body'><span class=\"q\">[call] incoming call from +15550004444, duration"
        " 113 s</span></div><div class='t'><span class='lt' title='2024-01-15 16:14:03 EST"
        " (UTC-05:00)'>Jan 15, 2024, 4:14:03 PM EST</span></div></div>"
    )
    rep = _check(tracer, f"<html><body>{bubble}</body></html>")
    assert any("cannot be told" in f.detail for f in rep.findings), rep.findings


def test_a_timeline_line_in_a_lead_form_no_pattern_knows_is_reported(tracer):
    # the unread-line count only counted lines its own lead pattern matched (Grok round 2)
    odd = TL_MSG.replace("EST</span>: ", "EST</span> (a new note): ")
    rep = _check(tracer, _timeline(odd))
    assert any("no check reads" in f.detail for f in rep.findings), rep.findings


# A time the tool itself stored, as the screen shows it since #310 (ui/records.py stamp): reading
# words in UTC to the second, the stored value as the hover title
STORED = "2026-12-19T07:35:50.132134Z"
STAMP = "<p>Audit run <span class='lt' title='{t}'>{w}</span></p>"


def test_tool_times_are_read_from_the_columns_the_tool_stores(tmp_path):
    db = tmp_path / "c.db"
    c = sqlite3.connect(db)
    c.executescript(
        "CREATE TABLE pipeline_runs (started_at_utc TEXT, finished_at_utc TEXT);"
        "CREATE TABLE audit_log (at_utc TEXT, payload_json TEXT);"
        "CREATE TABLE messages (ts_utc TEXT);"
        f"INSERT INTO pipeline_runs VALUES ('{STORED}', NULL);"
        "INSERT INTO audit_log VALUES ('2026-12-19T07:40:00Z',"
        ' \'{"finished_at_utc": "2026-12-19T07:41:02.5Z"}\');'
        "INSERT INTO messages VALUES ('2024-01-15T19:14:03Z');"
    )
    c.commit()
    c.close()
    # a record's own time (ts_utc) is not a tool time
    assert tc.tool_times(db) == {STORED, "2026-12-19T07:40:00Z", "2026-12-19T07:41:02.5Z"}


def test_a_tool_stored_time_is_checked_against_the_case_and_its_words(tracer):
    # #310 shows times the tool stored in reading words; the tracer read none of them
    tracer.stored_times = {STORED}
    good = STAMP.format(t=STORED, w="Dec 19, 2026, 7:35:50 AM UTC")
    rep = _check(tracer, _timeline(good))
    assert not _kinds(rep), rep.findings
    assert rep.counts["tool-stored times shown"] == 1
    for bad, what in (
        (STAMP.format(t="2026-12-19T07:36:50.132134Z", w="Dec 19, 2026, 7:36:50 AM UTC"), "store"),
        (STAMP.format(t=STORED, w="Dec 19, 2026, 7:36:50 AM UTC"), "reads"),
        (STAMP.format(t="yesterday", w="Dec 18, 2026"), "neither"),
    ):
        rep = _check(tracer, _timeline(bad))
        assert any(what in f.detail for f in rep.findings), (what, rep.findings)


def test_the_planter_moves_a_tool_stored_time_and_it_is_caught(tracer):
    import random

    tracer.stored_times = {STORED}
    page = _timeline(STAMP.format(t=STORED, w="Dec 19, 2026, 7:35:50 AM UTC"))
    planted = plant_faults.tool_minute(page, random.Random(1))  # noqa: S311
    assert planted is not None and "7:36:50 AM UTC" in planted[0]
    base = plant_faults.mismatches(tracer, "p.html", page, False)
    assert plant_faults.mismatches(tracer, "p.html", planted[0], False) - base


def test_a_bubble_time_fault_is_never_planted_on_a_tool_stored_time():
    # home.html holds only tool-stored times since #310: the bubble planter raised on them
    import random

    page = _timeline(STAMP.format(t=STORED, w="Dec 19, 2026, 7:35:50 AM UTC"))
    assert plant_faults.bubble_minute(page, random.Random(0)) is None  # noqa: S311


# ---- what must be there: a page that shows nothing must not pass (after the 2026-12-20 redesign)


@pytest.mark.parametrize(
    ("before", "after", "says"),
    [
        # the message, in markup no pattern reads (the redesigned claim page, before 0.4.0)
        ("<div class='msg target'>", "<div class='bubble target'>", "0 messages read"),
        ("As exported:", "Exported:", "whose exported time was not read"),
        ("<p>Searched", "<p>Seen 2024-01-15 14:20:00. Searched", "a time no check read"),
    ],
)
def test_what_no_check_reads_fails(tracer, before, after, says):
    assert before in PAGE
    rep = _check(tracer, PAGE.replace(before, after))
    assert any(says in f.detail for f in rep.findings if f.kind in tc.MISMATCH), rep.findings


def test_the_time_of_a_record_beside_a_stated_time_is_read(tracer):
    said = "<p>The record is within the stated time (2024-01-15 14:14:03 EST).</p><p>Searched"
    rep = _check(tracer, PAGE.replace("<p>Searched", said))
    assert rep.ok(), rep.findings
    assert rep.counts["records placed beside a stated time"] == 1
    after = said.replace("within the stated time", "4 min after it")
    assert _check(tracer, PAGE.replace("<p>Searched", after)).ok()
    rep = _check(tracer, PAGE.replace("<p>Searched", said.replace("14:14:03", "14:15:03")))
    assert _kinds(rep) == {tc.WRONG_TIME}


def test_two_pieces_found_anywhere_do_not_make_a_party(tracer):
    # "On" -> "Oo" passed as a name "Oo" (inside "Good") beside the document's own words
    tracer.u.add("source", "Good.")
    tracer.u.add("document", "On November 11, 2022, at about 9:35 p.m.")
    tracer.u.add("source", "groupme 9107")
    tracer.u.add("source", "DFIR Two")
    tracer.u.freeze()
    for shown, ok in (
        ("On November 11, 2022, at about 9:35 p.m.", True),
        ("Oo November 11, 2022, at about 9:35 p.m.", False),
        ("groupme 9107 DFIR Two", True),
        ("groupme 9107 dfir two", False),
        ("dfir two", False),
    ):
        page = PAGE.replace("<p>Searched", f'<p><span class="q">{shown}</span> Searched')
        bad = [f.shown for f in _check(tracer, page).findings if f.kind == tc.UNTRACED]
        assert (bad == []) is ok, (shown, bad)


def test_a_text_is_read_with_the_line_ends_its_page_has(tmp_path):
    p = tmp_path / "p.html"
    p.write_bytes(b"Hi Cheryl,\r\nCall me")
    assert tc.page_text(p) == "Hi Cheryl,\r\nCall me"


def test_a_full_trace_needs_every_claim_and_item_page_and_one_timeline(tracer):
    rid = "msg:p1:sms/message_row_id=7"
    item = f"ev:asm:C1:x|{rid}|h"
    tracer.claim_texts = {"C1": "She wrote back."}
    tracer.items = {"C1": {item: "supports"}}
    line = "<li>2024-01-15 14:14:03 EST (stored as 2024-01-15 19:14:03 UTC) <span class='mono'>"
    screen = f"{line}p1 sms/message_row_id=7 · {rid}</span></li>"
    report = f"<li>2024-01-15 14:14:03 EST, printed 1705346043: Hello · {rid}</span></li>"
    pages = {
        "claim_C1.html": "",
        "evidence_0001.html": "<p class='k-back'>"
        f"<a href='/claim?id=C1&amp;item={quote(item)}'>C1</a></p>",
        **{f"{x}.html": "" for x in tc.SCREENS},
        "report.html": report,
        "timeline.html": screen,
    }
    rep = tc.Report()
    tc.floor(tracer, pages, rep)
    assert rep.ok(), rep.findings
    for name in pages:
        rep = tc.Report()
        tc.floor(tracer, {k: v for k, v in pages.items() if k != name}, rep)
        assert not rep.ok(), name
        rep = tc.Report()
        tc.floor(tracer, {**pages, "report.html": "", "timeline.html": ""}, rep)
        assert any("shows none" in f.detail for f in rep.findings)


def test_a_ufdr_message_with_no_owner_mark_takes_its_side_from_its_chat(tmp_path):
    def party(name: str, owner: str = "", ident: str = "") -> str:
        cells = {"Identifier": ident, "Name": name, "IsPhoneOwner": owner}
        return (
            '<model type="Party">'
            + "".join(
                f'<field name="{k}"><value>{v}</value></field>' for k, v in cells.items() if v
            )
            + "</model>"
        )

    def message(sender: str) -> str:
        return f'<model type="InstantMessage"><modelField name="From">{sender}</modelField></model>'

    def ways(owner_marked: bool) -> list[str | None]:
        members = party("Me", "True" if owner_marked else "") + party("Bo") + party("", "", "77")
        sent = [
            party("Me"),
            party("Bo"),
            party("", "", "77"),
            party("Cy", "False"),
            party("System"),
        ]
        pkg = tmp_path / f"{owner_marked}.ufdr"
        with zipfile.ZipFile(pkg, "w") as z:
            z.writestr(
                "report.xml",
                '<project xmlns="http://pa.cellebrite.com/report/2.0"><decodedData>'
                '<modelType type="Chat"><model type="Chat"><multiModelField name="Participants">'
                f'{members}</multiModelField><multiModelField name="Messages">'
                f"{''.join(message(x) for x in sent)}</multiModelField></model></modelType>"
                "</decodedData></project>",
            )
        rows = tc.Ufdr(pkg, tmp_path).all_rows("Chat")[1:]
        return [tc._direction(r) for r in rows]

    # an app's own notice ("System") is nobody's message, so no side is read for it
    assert ways(True) == ["outgoing", "incoming", "incoming", "incoming", None]
    assert ways(False) == [None] * 5


@pytest.mark.parametrize(
    ("cells", "way"),
    [
        ({"state": "Outgoing"}, "outgoing"),
        ({"viewer_id_equals_sender_pk": "0"}, "incoming"),
        ({"type": 'Incoming <i data-feather="phone-incoming"></i>'}, "incoming"),
        ({"Folder": "Sent"}, "outgoing"),
        ({"state": "Outgoing", "from_me": "0"}, None),
        ({"message": "Outgoing"}, None),
    ],
)
def test_each_way_a_row_states_its_direction_is_read(cells, way):
    assert tc._direction(tc.Row("t rowid 1", cells)) == way


def test_a_message_shown_with_no_words_must_be_one_the_case_holds_with_none(tracer):
    page = PAGE.replace(
        '<span class="q">Hello there.</span></div>', '<span class="q"></span></div>'
    )
    assert page != PAGE
    rep = _check(tracer, page)
    assert tc.WRONG_VALUE in _kinds(rep)
    # another message of that second has no words: in another conversation it does not excuse
    # this one, and in this conversation the card's record still is not it
    tracer.recs["msg:p1:sms/message_row_id=7"].thread = "t1"
    for thread, says in (("t2", "no original row"), ("t1", "marked as the card's")):
        rid, at = "msg:p1:x", "2024-01-15T19:14:03Z"
        tracer.recs[rid] = tc.Rec(
            rid, "p1", "sms/x=9", "message", None, at, None, None, [""], thread=thread
        )
        tracer._no_words = None
        rep = _check(tracer, page)
        assert any(says in f.detail for f in rep.findings if f.kind == tc.WRONG_VALUE), thread


SEARCHED = "Messages between person:p1:x (signal 100) and acct:p1:bo; 3 searched"


@pytest.mark.parametrize(
    ("before", "after", "says"),
    [
        ("(signal 100)", "(signal 101)", "checks say this"),  # what a check searched
        ("Searched</b> Messages", "Searched</b> Calls", "no check says this"),
        ("<td>Found none.</td>", "", "the page has it 1 times"),  # two checks found none
        ("<td>Found none.</td>", "<td>Found 2.</td>", "no check says this"),  # the checks table
    ],
)
def test_what_each_check_searched_and_found_stands_on_the_page(tracer, before, after, says):
    tracer.claim_texts = {"C1": "She never wrote."}
    tracer.paragraphs = {"C1": "She never wrote."}
    tracer.details = {"C1": [SEARCHED, "Found none.", "Found none."]}
    searched = SEARCHED.replace(
        "person:p1:x", "<span title='person:p1:x'><span class=\"q\">Ann</span></span>"
    )
    page = (
        '<p><span class="q">She never wrote.</span></p>'
        f"<p class='gap-detail'><b>Searched</b> {searched}</p><p>Found none.</p>"
        "<table><tr><th>Check</th><th>Outcome</th><th>What was searched</th><th>Detail</th></tr>"
        "<tr><td>count</td><td>pass</td><td></td><td>Found none.</td></tr></table>"
    )

    def wrong(text: str) -> list[str]:
        rep = tc.Report()
        tracer.claim_page("claim_C1.html", text, rep)
        return [f.detail for f in rep.findings]

    assert not wrong(page)
    assert any(says in d for d in wrong(page.replace(before, after)))


def test_every_account_is_held_against_the_row_it_was_read_from(tracer):
    """An account table's rows hold no record of the case, so no page's records lead to them."""

    def found() -> set[str]:
        rep = tc.Report()
        tracer.accounts(rep)
        assert rep.counts["accounts held against their row"] == len(tracer.account_rows)
        return {f.shown for f in rep.findings}

    (rid, ident, _, rows), *_ = tracer.account_rows
    assert rows and not found()
    for ident_, name in (("+15550009999", None), (ident, "Someone Else"), ("someone.else", None)):
        tracer.account_rows = [(rid, ident_, name, rows)]
        assert len(found()) == 1
    tracer.account_rows = [
        (rid, "+1 (555) 000-1111", "+15550001111", rows)
    ]  # as another app writes it
    assert not found()


def test_a_text_or_a_time_a_ufdr_record_writes_twice_is_held_by_its_row():
    cells = {"Body": "hello", "Body#2": "bye", "Name": "Sam"}
    when = {"TimeStamp": "2026-03-05T21:31:00Z", "TimeStamp#2": "2026-03-05T22:31:00Z"}
    row = tc.Row("Chat[1]/Messages[1]", cells | when)
    both = " | ".join(when.values())
    assert row.twice("hello\n‖\nbye", tc._TEXT_FIELDS, "\n‖\n")
    assert row.twice(both, tc._WHEN_FIELDS, " | ")
    for wrong in ("hello", "hello\n‖\nbyes", "Sam\n‖\nbye", "hello\n‖\n", "hello\nbye", both):
        assert not row.twice(wrong, tc._TEXT_FIELDS, "\n‖\n")
    assert not row.twice(both.replace("22", "23"), tc._WHEN_FIELDS, " | ")


@pytest.mark.parametrize(
    ("stored", "faults"), [("hello\n‖\nbye", 0), ("hello", 1), ("bye", 1), ("hello\n‖\nquoted", 1)]
)
def test_a_text_kept_alone_where_its_record_writes_two_is_a_fault(tmp_path, stored, faults):
    """The quoted message's own text is no second text of the message that quotes it."""
    quoted = model("InstantMessage", field("Body", "quoted"))
    inside = one("EmbeddedMessage", quoted, "InstantMessage")
    message = [field("Body", "hello"), field("Body", "bye"), field("Body", "hello "), inside]
    chat = many("Messages", [model("InstantMessage", *message)], "InstantMessage")
    path = write_package(tmp_path / "p.ufdr", report_xml({"Chat": [model("Chat", chat)]}))
    (row,) = tc.Ufdr(path, tmp_path).rows("Chat[1]/Messages[1]")
    assert row.own == {"hello", "bye"}
    tracer = tc.Tracer.__new__(tc.Tracer)
    at = "Chat[1]/Messages[1]"
    rec = tc.Rec(f"msg:p:{at}", "p", at, "message", stored, None, None, None, [])
    tracer.recs = {rec.id: rec}
    tracer.pk, tracer.rows_of, tracer._way = {"p": None}, lambda _r: [row], lambda *_a: None
    rep = tc.Report()
    tracer.fields({rec.id}, rep)
    assert len(rep.findings) == faults, rep.findings

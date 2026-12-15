"""The independent citation tracer (eval/fidelity/trace_citations.py) and its planted faults.

Everything here is invented for the test: a one-table LEAPP output, a two-message UFDR report,
a case database with only the tables the tracer reads, and pages written by hand in the markup
the screens use.
"""

from __future__ import annotations

import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from eval.fidelity import plant_faults
from eval.fidelity import trace_citations as tc

ZONE = "America/New_York"
# 2024-01-15 19:14:03Z is 2:14:03 PM EST
TS = 1705346043


def _lava(path: Path) -> Path:
    db = path.parent / "_lava_artifacts.db"
    c = sqlite3.connect(db)
    c.execute(
        "CREATE TABLE sms (message_timestamp INTEGER, message_direction TEXT, sender TEXT,"
        " message TEXT, message_row_id TEXT)"
    )
    c.execute("INSERT INTO sms VALUES (?, 'Incoming', '+15550001111', 'Hello there.', '7')", (TS,))
    c.execute(
        "INSERT INTO sms VALUES (?, 'Outgoing', '+15550002222', 'On my way (soon).', '8')",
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
        "CREATE TABLE accounts (id TEXT, identifier TEXT);"
        "CREATE TABLE message_recipients (message_id TEXT, account_id TEXT);"
        "CREATE TABLE messages (id TEXT, source_id TEXT, locator TEXT, body TEXT, ts_utc TEXT,"
        " ts_raw TEXT, sender_account_id TEXT);"
        "CREATE TABLE calls (id TEXT, source_id TEXT, locator TEXT, ts_utc TEXT, ts_raw TEXT,"
        " duration_s INTEGER, from_account_id TEXT, to_account_id TEXT, app TEXT);"
        "CREATE TABLE contacts (id TEXT, source_id TEXT, locator TEXT, name TEXT,"
        " identifier TEXT);"
        "CREATE TABLE evidence_items (record_id TEXT);"
        "CREATE TABLE check_results (record_ids_json TEXT);"
        "CREATE TABLE threads (app TEXT);"
        "CREATE TABLE devices (label TEXT);"
        "INSERT INTO accounts VALUES ('acct:p1:Native Messages:+15550001111', '+15550001111');"
        "INSERT INTO threads VALUES ('Native Messages');"
        "INSERT INTO devices VALUES ('Device in p1.zip');"
        "INSERT INTO messages VALUES ('msg:p1:sms/message_row_id=7', 'p1',"
        " 'sms/message_row_id=7', 'Hello there.', '2024-01-15T19:14:03Z',"
        " '1705346043 (LEAPP UTC epoch)', 'acct:p1:Native Messages:+15550001111');"
        "INSERT INTO evidence_items VALUES ('msg:p1:sms/message_row_id=7');"
    )
    c.commit()
    c.close()
    return path


BUBBLE = (
    "<div class='item' id='ev:x|msg:p1:sms/message_row_id=7|h'>"
    "<div class='msg'><div class='who2' title='incoming'><span class=\"q\">Native Messages "
    "+15550001111</span></div><div class='body'><span class=\"q\">Hello there.</span></div>"
    "<div class='t'><span class='lt' title='2024-01-15 14:14:03 EST (UTC-05:00)'>Jan 15, 2024, "
    "2:14:03 PM EST</span></div></div></div>"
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
    with tc.Tracer(case, {"p1": pkg}, {"p1": ZONE}, claims, None, None) as t:
        t._pages = {}
        yield t
    assert not t.work.exists()  # the LEAPP database copied out of the zip is removed


def _check(t: tc.Tracer, text: str) -> tc.Report:
    rep = tc.Report()
    t.spans("p.html", text, rep)
    t.bubbles("p.html", text, rep)
    t.blocks("p.html", text, rep)
    t.ev_recs("p.html", text, rep)
    t.rec_tables("p.html", text, rep)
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
        "Native Messages +15550001111"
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

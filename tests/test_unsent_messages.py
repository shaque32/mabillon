"""A message whose own record says it was not sent, or whose status Mabillon does not know, is
stored with no direction and no sender, listed, and its status is kept (docs/ingest/sides.md, row
MU). The expected values are restated from that page, not from the importer."""

from __future__ import annotations

import itertools
import json
import sqlite3
from collections import Counter
from pathlib import Path

import pytest

from core.db import apply_schema
from core.ingest import ufdr_check
from core.ingest.ufdr import UfdrImporter
from eval.synthetic.ufdr import field, many, model, one, report_xml, ts_field, write_package
from tests.test_sides_table import _messages, _p, _plain_expectations

T = "2026-03-05T21:31:00.000-05:00"
KEY = "messages_not_shown_as_sent"

# what a Folder or Status may say, and what it says of a message: "sent" fits a sent message (a
# read state says nothing of the sending), "draft" that it never left the phone, "odd" nothing known
WORDS = {
    ("Status", "Read"): "sent",
    ("Status", "Delivered"): "sent",
    ("Status", "Unknown"): "sent",  # the tool's word for nothing stated
    ("Status", "Default"): "sent",
    ("Folder", "Sent Items"): "sent",
    ("Status", "Unread"): "sent",
    ("Status", "Unsent"): "draft",
    ("Status", "Draft"): "draft",
    ("Status", "Not sent"): "draft",
    ("Status", "NotSent"): "draft",
    ("Folder", "Drafts"): "draft",
    ("Folder", "Outbox"): "draft",
    ("Folder", "OutBox"): "draft",
    ("Folder", "Out Box"): "draft",
    ("Folder", "Out-box"): "draft",
    ("Folder", "OUT_BOX"): "draft",
    ("Status", "Un-sent"): "draft",
    ("Type", "Out Box"): "draft",
    ("Folder", "Out Mail Box"): "odd",
    ("Folder", "Sent Box"): "sent",
    ("Status", "Failed"): "odd",
    ("Status", "Pending"): "odd",
    ("Status", "Queued"): "odd",
    ("Status", "Sending"): "odd",
    ("Status", "Sent (failed)"): "odd",
    ("Status", "Entwurf"): "odd",
    ("Folder", "Papierkorb"): "odd",
    ("Type", "AppMessage"): "sent",
    ("Type", "Draft"): "draft",
    ("Type", "NotSent"): "draft",
    ("Type", "Failed"): "odd",
    ("Type", "Not delivered"): "odd",
}
STATED = {None: [], "out": [field("Direction", "Outgoing")], "in": [field("Direction", "Incoming")]}
CASES = list(itertools.product(WORDS, STATED, (None, "yes", "no"), (False, True)))


def says_sent(word: tuple[str, str]) -> bool:
    return word[1] in ("Sent Items", "Sent Box", "Sent (failed)", "Out Mail Box")


def want(word: tuple[str, str], s: str | None, o: str | None, r: bool) -> tuple[str, bool, bool]:
    """(direction, the sender stored, the receivers stored) of docs/ingest/sides.md."""
    says = WORDS[word]
    if says_sent(word):
        if s == "in":
            return "unknown", False, False  # M1: one says sent, another received
        s = "out"
    if s == "out" and (r and o != "yes"):
        return "unknown", False, False  # M4, M5
    if s == "in" and o == "yes" and not r:
        return "unknown", False, False  # M6
    came_in = s == "in" or (s is None and o != "yes" and (o == "no" or r))
    if says == "draft" or (says == "odd" and not came_in):
        return "unknown", False, True  # MU
    if s:
        return {"out": "outgoing", "in": "incoming"}[s], True, True
    if o == "yes":
        return "outgoing", True, True
    return ("incoming", True, True) if r else ("unknown", True, True)


def _package(tmp: Path, cases: list) -> Path:
    chats = []
    for i, (word, s, o, r) in enumerate(cases):
        msg = model(
            "InstantMessage",
            one("From", _p(f"s{i}", {"yes": True, "no": False}.get(o or ""))),
            many("To", [_p(f"r{i}", True if r else None)]),
            field("Body", f"case {i}"),
            ts_field("TimeStamp", T),
            *STATED[s],
            field(*word),
            id=f"m{i}",
        )
        chats.append(
            model(
                "Chat",
                field("Source", "Signal"),
                field("Id", f"chat{i}"),
                many("Messages", [msg], "InstantMessage"),
                id=f"c{i}",
            )
        )
    return write_package(tmp / "p.ufdr", report_xml({"Chat": chats}))


def _import(path: Path) -> tuple[sqlite3.Connection, dict]:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    UfdrImporter(source_id="u1").import_source(path, conn)
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    return conn, json.loads(payload)


def test_every_status_word_beside_every_side(tmp_path):
    path = _package(tmp_path, CASES)
    conn, payload = _import(path)
    got, plain = _messages(conn), _plain_expectations(path, tmp_path / "plain")
    listed = payload[KEY]
    wrong = []
    for i, case in enumerate(CASES):
        loc = f"Chat[{i + 1}]/Messages[1]"
        direction, sender, receivers = want(*case)
        sides = (direction, f"s{i}" if sender else None, [f"r{i}"] if receivers else [])
        if got[loc] != sides:
            wrong.append((case, "importer", got[loc], sides))
        p = plain[loc]
        said = (p["direction"], p["party"]["sender"], p["party"]["recipients"])
        if said != sides:
            wrong.append((case, "import rules", said, sides))
        both_ways = direction == "unknown" and case[1] == "in" and says_sent(case[0])  # M1
        held = direction == "unknown" and not sender
        held = held and (receivers or WORDS[case[0]] != "sent" or both_ways)
        if (f"msg:u1:{loc}" in listed) != held:
            wrong.append((case, "listed", held))
        elif held and list(case[0]) not in listed[f"msg:u1:{loc}"]:  # M1: both columns
            wrong.append((case, "its status", listed[f"msg:u1:{loc}"]))
    assert not wrong, wrong[:6]
    assert ufdr_check.run(path).shareable["differences"] == 0
    n = len(listed)
    assert payload["counts"]["messages_not_shown_as_sent"] == n
    flags = Counter()
    for t in payload["tables"]:
        flags.update(t["flag_counts"])
    # one whose columns only say both ways has row M1's flag
    m1 = sum(c[1] == "in" and says_sent(c[0]) and WORDS[c[0]] == "sent" for c in CASES)
    assert m1 and flags["not_shown_as_sent"] == n - m1
    # any other message with a status Mabillon does not know keeps its sides and is listed
    odd = sum(WORDS[c[0]] == "odd" and want(*c)[1] for c in CASES)
    assert odd and flags["status_not_read"] == odd


@pytest.mark.parametrize(
    "folder,status", [("Drafts", "Unsent"), ("Sent", "Unsent"), ("Outbox", None)]
)
@pytest.mark.parametrize("roles", [("From", "To"), (None, "To"), (None, None)])
def test_a_top_level_text_that_was_not_sent(tmp_path, folder, status, roles):
    """An SMS or MMS in no chat, naming both sides or only the other one: no direction, and
    nobody is stored as its sender."""
    named = [_p("+15550100001", True, roles[0])] if roles[0] else []
    named.append(_p("+15550100002", None, roles[1]))
    said = [field("Folder", folder)] + ([field("Status", status)] if status else [])
    records = {
        k: [model(k, many("Parties", named), field("Body", "hi"), ts_field("TimeStamp", T), *said)]
        for k in ("SMS", "MMS")
    }
    path = write_package(tmp_path / "p.ufdr", report_xml(records))
    conn, payload = _import(path)
    for k in ("SMS", "MMS"):
        direction, sender, _receivers = _messages(conn)[f"{k}[1]"]
        assert (direction, sender) == ("unknown", None)
        # what does not fit a sent message; a Folder "Sent" does
        pairs = [["Folder", folder]] if folder != "Sent" else []
        pairs += [["Status", status]] if status else []
        assert payload[KEY][f"msg:u1:{k}[1]"] == pairs
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_dropped_copy_is_not_listed(tmp_path):
    """A message held twice is stored once, and listed once."""

    def chat(i: int) -> str:
        msg = model(
            "InstantMessage", one("From", _p("+15550100001", True)),
            many("To", [_p("+15550100002")]), field("Body", "hi"), ts_field("TimeStamp", T),
            field("Identifier", "abc"), field("Status", "Unsent"), id=f"m{i}",
        )  # fmt: skip
        return model("Chat", field("Source", "Signal"), field("Id", "c"),
                     many("Messages", [msg], "InstantMessage"), id=f"c{i}")  # fmt: skip

    path = write_package(tmp_path / "p.ufdr", report_xml({"Chat": [chat(1), chat(2)]}))
    conn, payload = _import(path)
    ids = {i for (i,) in conn.execute("SELECT id FROM messages")}
    assert set(payload[KEY]) == ids
    assert payload["counts"]["messages_not_shown_as_sent"] == len(ids)


def test_a_type_says_so_on_a_text_of_its_own_too(tmp_path):
    """A standalone SMS, read apart from a chat's messages."""
    texts = [
        model("SMS", field("Source", "SMS"), one("From", _p("me", True)), many("To", [_p("jo")]),
              field("Body", kind), ts_field("TimeStamp", T), field("Type", kind), id=kind)
        for kind in ("Sms", "Draft")
    ]  # fmt: skip
    path = write_package(tmp_path / "p.ufdr", report_xml({"SMS": texts}))
    conn, payload = _import(path)
    got = dict(conn.execute("SELECT body, direction FROM messages"))
    assert got == {"Sms": "outgoing", "Draft": "unknown"}
    assert payload[KEY] == {"msg:u1:SMS[2]": [["Type", "Draft"]]}
    assert ufdr_check.run(path).shareable["differences"] == 0


def _held(sender: str, status: str) -> str:
    """One message of a chat, with the same id, words, time and receiver each time."""
    return model("InstantMessage", field("Source", "iMessage"), one("From", _p(sender)),
                 many("To", [_p("jo")]), field("Body", "at nine"), ts_field("TimeStamp", T),
                 field("Identifier", "0F8FAD5B-D9CB-469F-A165-70867728950E"),
                 field("Status", status))  # fmt: skip


@pytest.mark.parametrize("second", [("ann", "Failed"), ("bea", "Failed"), ("ann", "Draft")])
def test_two_unsent_messages_are_one_only_when_they_say_the_same(tmp_path, second):
    first = ("ann", "Failed")
    chats = [
        model("Chat", field("Source", "iMessage"), field("Id", f"c{i}"),
              many("Messages", [_held(*said)], "InstantMessage"))
        for i, said in enumerate((first, second))
    ]  # fmt: skip
    path = write_package(tmp_path / "p.ufdr", report_xml({"Chat": chats}))
    conn, payload = _import(path)
    kept = 1 if second == first else 2
    assert conn.execute("SELECT count(*) FROM messages").fetchone() == (kept,)
    assert len(payload.get("numbered_copy_records", [])) == (0 if kept == 1 else 2)

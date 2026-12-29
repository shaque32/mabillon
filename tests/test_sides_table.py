"""Every combination in the side and direction tables of docs/ingest/sides.md, imported from
synthetic UFDR packages: what the importer stores, what ufdr-check reads, and what the import
check's rules (eval/validation/import_rules.py) expect must all be the table's row. The expected
values here are restated from the table itself (`want_message`, `want_call`), not from any of
the three. Then the shapes the scored import check of 2026-12-16 found (G1, G2, groups B to D),
rebuilt with synthetic identifiers."""

from __future__ import annotations

import itertools
import json
import sqlite3
from pathlib import Path

import pytest

from core.db import apply_schema
from core.ingest import coverage, ufdr_check
from core.ingest.axiom import AxiomImporter
from core.ingest.ufdr import UfdrImporter
from eval.synthetic.axiom import report_xml as axiom_report_xml
from eval.synthetic.axiom import write_xml
from eval.synthetic.ufdr import (
    field,
    many,
    model,
    one,
    related,
    report_xml,
    ts_field,
    write_package,
)
from eval.validation import import_check, import_rules

T = "2026-03-05T21:31:00.000-05:00"
APP = "Signal"  # an app whose identifiers are compared as written


def _p(ident: str | None, mark: bool | None = None, role: str | None = None,
       name: str | None = None) -> str:  # fmt: skip
    """A party; IsPhoneOwner written only when `mark` is not None (None: nothing said)."""
    parts = [field("Identifier", ident), field("Name", name)]
    if role is not None:
        parts.append(field("Role", role, "PartyRole"))
    if mark is not None:
        parts.append(field("IsPhoneOwner", "True" if mark else "False", "Boolean"))
    return model("Party", *parts)


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    return conn


def _import(path: Path) -> tuple[sqlite3.Connection, dict]:
    conn = _db()
    UfdrImporter(source_id="u1").import_source(path, conn)
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    return conn, json.loads(payload)


def _messages(conn: sqlite3.Connection) -> dict[str, tuple[str, str | None, list[str]]]:
    out = {}
    for mid, loc, direction, sender in conn.execute(
        "SELECT m.id, m.locator, m.direction, a.identifier FROM messages m"
        " LEFT JOIN accounts a ON a.id = m.sender_account_id"
    ):
        recips = sorted(i for (i,) in conn.execute(
            "SELECT a.identifier FROM message_recipients r JOIN accounts a ON a.id = r.account_id"
            " WHERE r.message_id = ?", (mid,)))  # fmt: skip
        out[loc] = (direction, sender, recips)
    return out


def _calls(conn: sqlite3.Connection) -> dict[str, tuple[str, str | None, str | None]]:
    return {
        loc: (d, f, t)
        for loc, d, f, t in conn.execute(
            "SELECT c.locator, c.direction, a.identifier, b.identifier FROM calls c"
            " LEFT JOIN accounts a ON a.id = c.from_account_id"
            " LEFT JOIN accounts b ON b.id = c.to_account_id"
        )
    }


def _plain_expectations(path: Path, tmp: Path) -> dict[str, dict]:
    """What the import check's rules expect for every message and call, from the plain rows."""
    plain = import_check.plain_dump(path, tmp)
    rows = {k: list(plain.full[k]) for k in ("messages", "calls", "contacts", "chats", "accounts")}
    chats = {c["locator"]: c for c in rows["chats"]}
    own = import_rules.owners(rows)
    out: dict[str, dict] = {}
    for r in rows["messages"]:
        chat = chats.get(r["locator"].split("/", 1)[0]) if "/" in r["locator"] else None
        out[r["locator"]] = import_rules.message(r, chat, own)
    for r in rows["calls"]:
        out[r["locator"]] = import_rules.call(r, own)
    return out


# ---------------------------------------------------------------- the message table

# S: what the direction columns say; "alone" = Status only
S_COLUMNS = {
    None: [],
    "out": [field("Direction", "Outgoing")],
    "in": [field("Direction", "Incoming")],
    "both": [field("Direction", "Outgoing"), field("Folder", "Inbox")],
    "out_alone": [field("Status", "Sent")],
    "in_alone": [field("Status", "Received")],
}
# O: the sender's marks. "no_other" (O Other): the sender carries none, another member is the
# owner's: an inference, so it only makes a stated Sent disagree (M4)
O_MARKS = (None, "yes", "no", "both", "no_other")
R_MARKS = (False, True)  # whether the written To carries the owner's mark
ALSO = (False, True)  # whether the To also names the sender


def want_message(s: str | None, o: str | None, r: bool, also: bool) -> tuple[str, bool, str]:
    """(stored direction, whether the sides are stored as written, the deciding row) by
    docs/ingest/sides.md."""
    stated = {"out_alone": "out", "in_alone": "in"}.get(s or "", s)
    alone = s in ("out_alone", "in_alone")
    if stated == "both":
        return "unknown", False, "M1"
    if o == "both":
        return "unknown", False, "M2"
    if also:
        return "unknown", False, "M3"
    if stated == "out" and (o == "no_other" or (o == "no" and r)):
        # O No counts only where the owner is known for the app: here only the To's mark
        return "unknown", False, "M4"
    if stated == "out" and o is None and r:
        return "unknown", False, "M5"
    if stated == "in" and o == "yes" and not r:
        return "unknown", False, "M6"
    if alone and stated == "out" and o != "yes":
        return "unknown", True, "M7"
    if alone and stated == "in" and not r:
        # O No counts only where the owner is known for the app: here only the To's mark
        return "unknown", True, "M8"
    if stated == "out":
        return "outgoing", True, "M9"
    if stated == "in":
        return "incoming", True, "M10"
    if o == "yes":
        return "outgoing", True, "M11"
    if o == "no":
        # M12 needs the owner known for the app: here only the To's mark names one
        return ("incoming", True, "M12") if r else ("unknown", True, "M14")
    if r:
        return "incoming", True, "M13"
    return "unknown", True, "M14"


MESSAGE_CASES = list(itertools.product(S_COLUMNS, O_MARKS, R_MARKS, ALSO))


def _message_chat(i: int, s: str | None, o: str | None, r: bool, also: bool) -> str:
    """One chat per combination, with identifiers of its own, so no record's owner mark makes
    another's sender a known owner."""
    snd, rcv, other = f"s{i}", f"r{i}", f"x{i}"
    from_mark = {"yes": True, "no": False, "both": True}.get(o or "")
    to = [_p(rcv, True if r else None)] + ([_p(snd)] if also else [])
    members = [_p(rcv)]
    if o == "both":
        members.append(_p(snd, False))  # the chat says not the owner, the From says it is
    if o == "no_other":
        members.append(_p(other, True))
    msg = model(
        "InstantMessage",
        one("From", _p(snd, from_mark)),
        many("To", to),
        field("Body", f"case {i}"),
        ts_field("TimeStamp", T),
        *S_COLUMNS[s],
        id=f"m{i}",
    )
    return model(
        "Chat",
        field("Source", APP),
        field("Id", f"chat{i}"),
        many("Participants", members),
        many("Messages", [msg], "InstantMessage"),
        id=f"c{i}",
    )


@pytest.fixture(scope="module")
def message_package(tmp_path_factory) -> Path:
    chats = [_message_chat(i, *case) for i, case in enumerate(MESSAGE_CASES)]
    path = tmp_path_factory.mktemp("sides") / "messages.ufdr"
    return write_package(path, report_xml({"Chat": chats}))


def test_every_message_combination_is_stored_as_the_table_says(message_package, tmp_path):
    conn, payload = _import(message_package)
    got = _messages(conn)
    plain = _plain_expectations(message_package, tmp_path / "plain")
    assert len(got) == len(MESSAGE_CASES) == 120
    for i, case in enumerate(MESSAGE_CASES):
        loc = f"Chat[{i + 1}]/Messages[1]"
        direction, as_written, _row = want_message(*case)
        sides = (f"s{i}", [f"r{i}", f"s{i}"] if case[3] else [f"r{i}"])
        want = (direction, *sides) if as_written else (direction, None, [])
        stored = got[loc]
        assert (stored[0], stored[1], sorted(stored[2])) == (want[0], want[1], sorted(want[2])), (
            case
        )
        # the import check's rules, restated from the same table, expect the same
        p = plain[loc]
        assert p["direction"] == direction, case
        assert p["party"] == {"sender": want[1], "recipients": sorted(set(want[2]))}, case
    # ufdr-check reads the package apart from the importer and finds no difference
    assert ufdr_check.run(message_package).shareable["differences"] == 0
    # every row of the table is met, and each disagreement is counted on the attention line
    rows = [want_message(*c)[2] for c in MESSAGE_CASES]
    assert set(rows) == {f"M{n}" for n in range(1, 15)}
    counts = payload["counts"]
    for counter, named in (
        ("messages_direction_columns_disagree", {"M1"}),
        ("messages_owner_marks_disagree", {"M2"}),
        ("messages_sender_also_receiver", {"M3"}),
        ("messages_direction_disagrees_with_owner_marks", {"M4", "M5", "M6"}),
        ("messages_direction_only_in_status", {"M7", "M8"}),
    ):
        assert counts.get(counter, 0) == sum(x in named for x in rows), counter


# ---------------------------------------------------------------- the call table

D_COLUMNS = {
    "in": [field("Direction", "Incoming")],
    "out": [field("Direction", "Outgoing")],
    "missed": [field("Direction", "Incoming"), field("Status", "Missed")],
    "none": [],
    "clash": [field("Direction", "Outgoing"), field("Type", "Incoming")],
}
MARKS = (None, True, False)


def want_call(
    d: str, layout: str, a: bool | None, b: bool | None, account: bool = False
) -> tuple[str, str | None, str | None, str]:
    """(direction, caller, callee, the deciding row) by docs/ingest/sides.md. `layout`:
    "roled" (Parties with Role From then To, marks a and b), "same" (one identifier on both
    sides), or "unroled" (two parties with Role General, marks a and b). `account`: a
    UserAccount names the owner on the call's app; a mark false counts only where the owner is
    known for the app (that, or a party of the call marked true)."""
    known = account or a is True or b is True
    stated = {"in": "incoming", "out": "outgoing", "missed": "missed", "none": "unknown",
              "clash": "unknown"}[d]  # fmt: skip
    if d == "clash":
        return "unknown", None, None, "C1"
    if layout == "unroled":
        if a is True and b is True:
            return "unknown", None, None, "C3"
        owner = "p" if a is True else "q" if b is True else None
        other = "q" if owner == "p" else "p"
        if stated == "outgoing":
            return ("outgoing", owner, other, "C8") if owner else ("outgoing", None, "p", "C13")
        if stated in ("incoming", "missed"):
            return (stated, other, owner, "C9") if owner else (stated, "p", None, "C13")
        return "unknown", None, None, "C12"
    if a is True and b is True:
        return "unknown", None, None, "C2"
    if layout == "same":
        return "unknown", None, None, "C4"
    if stated in ("incoming", "missed") and (a is True or (known and b is False)):
        return "unknown", None, None, "C5"
    if stated == "outgoing" and (b is True or (known and a is False)):
        return "unknown", None, None, "C6"
    return stated, "p", "q", "C7"


CALL_CASES = list(itertools.product(D_COLUMNS, ("roled", "same", "unroled"), MARKS, MARKS))


def _call_model(i: int, d: str, layout: str, a: bool | None, b: bool | None) -> str:
    p, q = f"p{i}", (f"p{i}" if layout == "same" else f"q{i}")
    roles = ("General", "General") if layout == "unroled" else ("From", "To")
    return model(
        "Call",
        field("Source", APP),
        ts_field("TimeStamp", T),
        *D_COLUMNS[d],
        many("Parties", [_p(p, a, roles[0]), _p(q, b, roles[1])]),
        id=f"k{i}",
    )


@pytest.mark.parametrize("account", [False, True])
def test_every_call_combination_is_stored_as_the_table_says(tmp_path, account):
    records = {"Call": [_call_model(i, *c) for i, c in enumerate(CALL_CASES)]}
    if account:  # the owner known for the app: a mark false on a side counts (C5, C6)
        records["UserAccount"] = [model("UserAccount", field("Source", APP),
                                        field("Username", "me-acct"))]  # fmt: skip
    path = write_package(tmp_path / "calls.ufdr", report_xml(records))
    conn, payload = _import(path)
    got = _calls(conn)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert len(got) == len(CALL_CASES) == 135
    for i, case in enumerate(CALL_CASES):
        loc = f"Call[{i + 1}]"
        d, caller, callee, _row = want_call(*case, account)
        ids = {"p": f"p{i}", "q": f"q{i}", None: None}
        want = (d, ids[caller], ids[callee])
        assert got[loc] == want, case
        assert plain[loc]["direction"] == d, case
        assert plain[loc]["party"] == {"caller": want[1], "callee": want[2]}, case
    assert ufdr_check.run(path).shareable["differences"] == 0
    rows = [want_call(*c, account)[3] for c in CALL_CASES]
    # C10 and C11 decide a call with one party (test_a_call_with_one_party_and_no_role)
    assert set(rows) == {f"C{n}" for n in range(1, 14)} - {"C10", "C11"}
    counts = payload["counts"]
    for counter, named in (
        ("calls_direction_columns_disagree", {"C1"}),
        ("calls_owner_marks_disagree", {"C2", "C3"}),
        ("calls_one_party_both_sides", {"C4"}),
        ("calls_direction_disagrees_with_owner_marks", {"C5", "C6"}),
        ("calls_with_extra_parties_dropped", {"C13"}),
    ):
        assert counts.get(counter, 0) == sum(x in named for x in rows), counter
    (table,) = [t for t in payload["tables"] if t["record_type"] == "Call"]
    assert table["flag_counts"]["call_sides_disagree"] == sum(
        x in {"C1", "C2", "C3", "C4", "C5", "C6"} for x in rows
    )
    assert table["flag_counts"]["call_party_unattributed"] == rows.count("C12")
    assert table["flag_counts"]["call_side_names_several"] == rows.count("C13")


@pytest.mark.parametrize(
    ("d", "want"), [("out", ("outgoing", None, "p")), ("in", ("incoming", "p", None))]
)
def test_a_call_with_one_party_and_no_role(tmp_path, d, want):  # C10, C11
    call = model("Call", field("Source", APP), ts_field("TimeStamp", T), *D_COLUMNS[d],
                 many("Parties", [_p("p", None, "General")]), id="k")  # fmt: skip
    path = write_package(tmp_path / "one.ufdr", report_xml({"Call": [call]}))
    conn, _payload = _import(path)
    assert _calls(conn) == {"Call[1]": want}
    plain = _plain_expectations(path, tmp_path / "plain")["Call[1]"]
    assert (plain["direction"], *plain["party"].values()) == want
    assert ufdr_check.run(path).shareable["differences"] == 0


# ---------------------------------------------------------------- the shapes the scored check found


def _shapes_package(path: Path) -> Path:
    """Each shape of SHAPES_BASELINE.md (project files, run 2), with synthetic identifiers."""
    me = "own-1"
    chats = [
        # G2: Line, Status Sent on a received message; the chat marks the owner's id
        model("Chat", field("Source", "Line"), field("Id", "g2"),
              many("Participants", [_p(me, True), _p("line-ann", False)]),
              many("Messages", [model("InstantMessage", one("From", _p("line-ann")),
                                      field("Body", "g2"), ts_field("TimeStamp", T),
                                      field("Status", "Sent"), id="g2m")], "InstantMessage"),
              id="cg2"),
        # C: Threema, Status Sent alone, no From, To or members
        model("Chat", field("Source", "Threema"),
              many("Messages", [model("InstantMessage", field("Body", "c"),
                                      ts_field("TimeStamp", T), field("Status", "Sent"),
                                      id="cm")], "InstantMessage"), id="cc"),
        # B: imo, the sender also in To
        model("Chat", field("Source", "imo"), field("Id", "imo"),
              many("Messages", [model("InstantMessage", one("From", _p("imo-bo", False)),
                                      many("To", [_p("imo-bo", False)]), field("Body", "b"),
                                      ts_field("TimeStamp", T), id="bm")], "InstantMessage"),
              id="cb"),
        # D: WhatsApp From marked not the owner, nothing else said
        model("Chat", field("Source", "WhatsApp"), field("Id", "wa"),
              many("Messages", [model("InstantMessage",
                                      one("From", _p("0@s.whatsapp.net", False)),
                                      field("Body", "d1"), ts_field("TimeStamp", T),
                                      id="dm1")], "InstantMessage"), id="cd1"),
        # D: Wickr, name-only From marked not the owner
        model("Chat", field("Source", "Wickr Pro"), field("Id", "wk"),
              many("Messages", [model("InstantMessage",
                                      one("From", _p(None, False, name="Cy")),
                                      field("Body", "d2"), ts_field("TimeStamp", T),
                                      id="dm2")], "InstantMessage"), id="cd2"),
    ]  # fmt: skip
    # D: a top-level message whose From is marked the owner's and names no one
    instant = [model("InstantMessage", field("Source", "Native Messages"),
                     one("From", model("Party", field("IsPhoneOwner", "True", "Boolean"))),
                     field("Body", "d3"), ts_field("TimeStamp", T), id="dm3")]  # fmt: skip
    calls = [
        # G1: Instagram, Role General, Outgoing, one party marked the owner's
        model("Call", field("Source", "Instagram"), ts_field("TimeStamp", T),
              field("Direction", "Outgoing"),
              many("Parties", [_p("ig-other", False, "General"), _p("ig-me", True, "General")]),
              id="g1"),
        # B: Wickr, Incoming with the owner as From
        model("Call", field("Source", "Wickr Pro"), ts_field("TimeStamp", T),
              field("Direction", "Incoming"),
              many("Parties", [_p("wk-me", True, "From"), _p("wk-di", False, "To")]), id="b1"),
        # B: Discord, Incoming, one id on both sides, To marked not the owner's
        model("Call", field("Source", "Discord"), ts_field("TimeStamp", T),
              field("Direction", "Incoming"),
              many("Parties", [_p("dc-1", False, "From"), _p("dc-1", False, "To")]), id="b2"),
        # D: Instagram, Direction Incoming with Status Unknown, which says nothing
        model("Call", field("Source", "Instagram"), ts_field("TimeStamp", T),
              field("Direction", "Incoming"), field("Status", "Unknown"),
              many("Parties", [_p("ig-x", False, "From"), _p("ig-me", True, "To")]), id="d4"),
    ]  # fmt: skip
    return write_package(path, report_xml({"Chat": chats, "InstantMessage": instant,
                                           "Call": calls}))  # fmt: skip


def test_the_shapes_the_scored_check_found_store_what_the_table_says(tmp_path):
    path = _shapes_package(tmp_path / "shapes.ufdr")
    conn, payload = _import(path)
    msgs, calls = _messages(conn), _calls(conn)
    assert msgs["Chat[1]/Messages[1]"] == ("unknown", None, [])  # G2: M4, was outgoing
    assert msgs["Chat[2]/Messages[1]"][0] == "unknown"  # C: M7, was outgoing
    assert msgs["Chat[3]/Messages[1]"] == ("unknown", None, [])  # B imo: M3
    # D: marked not the owner where the package names no owner for the app: M14 (overseer)
    assert msgs["Chat[4]/Messages[1]"][:2] == ("unknown", "0@s.whatsapp.net")
    assert msgs["Chat[5]/Messages[1]"][:2] == ("unknown", "Cy")  # name-only
    assert msgs["InstantMessage[1]"][0] == "outgoing"  # D: M11, the owner's mark alone
    assert calls["Call[1]"] == ("outgoing", "ig-me", "ig-other")  # G1: C8, was callee = owner
    assert calls["Call[2]"] == ("unknown", None, None)  # B Wickr: C5, was incoming
    assert calls["Call[3]"] == ("unknown", None, None)  # B Discord: C4, was incoming
    assert calls["Call[4]"] == ("incoming", "ig-x", "ig-me")  # D: C7, was unknown
    counts = payload["counts"]
    assert counts["messages_direction_disagrees_with_owner_marks"] == 1
    assert counts["messages_direction_only_in_status"] == 1
    assert counts["messages_sender_also_receiver"] == 1
    assert counts["calls_direction_disagrees_with_owner_marks"] == 1
    assert counts["calls_one_party_both_sides"] == 1
    assert ufdr_check.run(path).shareable["differences"] == 0
    # the import check's rules expect the same
    plain = _plain_expectations(path, tmp_path / "plain")
    for loc, (d, *_rest) in {**msgs, **calls}.items():
        want = plain[loc]
        assert want["direction"] == d or d in (want.get("alternatives") or {}), loc


# ---------------------------------------------------------------- where a record sits


def _order_chats() -> list[str]:
    """Records whose direction only the phone's own accounts settle (rows M7, M11-M14), with
    the owner's mark on one record only: each must be stored the same wherever it sits."""
    me, jo = "me-9", "jo-9"

    def chat(key: str, body: str, frm: str | None, frm_mark: bool | None, to: str,
             *cols: str) -> str:  # fmt: skip
        msg = model("InstantMessage", one("From", _p(frm, frm_mark)) if frm else "",
                    many("To", [_p(to)]), field("Body", body), ts_field("TimeStamp", T),
                    *cols, id=f"o-{key}")  # fmt: skip
        return model("Chat", field("Source", APP), field("Id", key),
                     many("Messages", [msg], "InstantMessage"), id=f"oc-{key}")  # fmt: skip

    return [
        chat("mark", "the owner's mark", me, True, jo),  # M11 by its own mark: names me-9
        chat("m11", "from me, no mark", me, None, jo),  # M11 by the known owner
        chat("m12", "from me, marked not", me, False, jo),  # disagrees with the known owner
        chat("m13", "to me, no mark", jo, None, me),  # M13 by the known owner
        chat("m7", "status sent, from me", me, None, jo, field("Status", "Sent")),  # M7 settled
        chat("m14", "nobody known", "zed-9", None, "amy-9"),  # M14
    ]


def _order_sms() -> list[str]:
    """A top-level SMS whose role-less counterpart is placed by a direction the owner settles."""
    return [
        model("SMS", field("Source", "SMS"), one("From", _p("+15550109999")),
              many("Parties", [_p("+15550108888")]), field("Body", "sms from me"),
              ts_field("TimeStamp", T), id="o-sms"),
        model("SMS", field("Source", "SMS"), one("From", _p("+15550109999", True)),
              many("Parties", [_p("+15550107777")]), field("Body", "sms marked"),
              ts_field("TimeStamp", T), field("Folder", "Sent"), id="o-sms-mark"),
    ]  # fmt: skip


def _by_body(conn: sqlite3.Connection) -> dict[str, tuple]:
    out = {}
    for mid, body, direction, sender in conn.execute(
        "SELECT m.id, m.body, m.direction, a.identifier FROM messages m"
        " LEFT JOIN accounts a ON a.id = m.sender_account_id"
    ):
        recips = sorted(i for (i,) in conn.execute(
            "SELECT a.identifier FROM message_recipients r JOIN accounts a ON a.id = r.account_id"
            " WHERE r.message_id = ?", (mid,)))  # fmt: skip
        out[body] = (direction, sender, recips)
    return out


def test_where_a_record_sits_never_changes_what_is_stored(tmp_path):
    """Overseer on #325: the owner's accounts settle rows M7 and M11-M14, so the importer
    decides those once every record is read. The same records in file order and reversed store
    the same sides and directions, every message combination of the table included."""
    combos = [_message_chat(i, *case) for i, case in enumerate(MESSAGE_CASES)]
    chats = _order_chats() + combos
    got = []
    for name, cs, sms in (("forward", chats, _order_sms()),
                          ("reversed", chats[::-1], _order_sms()[::-1])):  # fmt: skip
        path = write_package(tmp_path / f"{name}.ufdr", report_xml({"Chat": cs, "SMS": sms}))
        conn, payload = _import(path)
        threads = dict(conn.execute("SELECT body, thread_id FROM messages"))
        got.append((_by_body(conn), {k: v for k, v in payload["counts"].items()
                                     if k.startswith(("direction", "messages_", "threads"))},
                    threads))  # fmt: skip
    (forward, counts_f, threads_f), (backward, counts_b, threads_b) = got
    assert forward == backward and counts_f == counts_b
    assert threads_f == threads_b  # the thread too (Claude review on #325)
    assert threads_f["sms from me"].endswith(":sms:+15550108888")
    assert forward["from me, no mark"] == ("outgoing", "me-9", ["jo-9"])
    # marked not the owner's where no owner is named for its chat or app: M14, sides kept
    assert forward["from me, marked not"] == ("unknown", "me-9", ["jo-9"])
    assert forward["to me, no mark"] == ("incoming", "jo-9", ["me-9"])
    assert forward["status sent, from me"][0] == "outgoing"
    assert forward["nobody known"][0] == "unknown"
    # the counterpart goes to the receivers once the owner's later mark settles it as sent
    assert forward["sms from me"] == ("outgoing", "+15550109999", ["+15550108888"])


# ------------------------------------------------------- every counter on the attention line


def _one_message(*parts: str, members: tuple[str, ...] = ()) -> dict[str, list[str]]:
    msg = model("InstantMessage", *parts, field("Body", "one"), ts_field("TimeStamp", T),
                id="one")  # fmt: skip
    chat = model("Chat", field("Source", APP), field("Id", "one"),
                 many("Participants", list(members)), many("Messages", [msg], "InstantMessage"),
                 id="c-one")  # fmt: skip
    return {"Chat": [chat]}


def _one_call(*parts: str) -> dict[str, list[str]]:
    return {"Call": [model("Call", field("Source", APP), ts_field("TimeStamp", T), *parts,
                           id="k-one")]}  # fmt: skip


_FROM_TO = (one("From", _p("a1")), many("To", [_p("b1")]))
COUNTERS = [
    # (counter, the flag that lists it, one record of its row)
    ("messages_direction_columns_disagree", "direction_columns_disagree",
     _one_message(*_FROM_TO, field("Direction", "Outgoing"), field("Folder", "Inbox"))),
    ("messages_sides_written_twice", "sides_written_twice",
     _one_message(many("From", [_p("a1"), _p("c1")]), many("To", [_p("b1")]))),
    ("calls_sides_written_twice", "call_sides_disagree",
     _one_call(field("Direction", "Incoming"),
               many("Parties", [_p("a1", None, "From"), _p("c1", None, "From")]))),
    ("messages_owner_marks_disagree", "owner_marks_disagree",
     _one_message(one("From", _p("a1", True)), many("To", [_p("b1")]),
                  members=(_p("a1", False),))),
    ("messages_sender_also_receiver", "sender_also_receiver",
     _one_message(one("From", _p("a1")), many("To", [_p("a1")]))),
    ("messages_direction_disagrees_with_owner_marks", "direction_disagrees_with_owner_marks",
     _one_message(one("From", _p("a1", False)), many("To", [_p("b1")]),
                  field("Direction", "Outgoing"), members=(_p("me-1", True),))),
    ("messages_direction_only_in_status", "direction_only_in_status",
     _one_message(*_FROM_TO, field("Status", "Sent"))),
    ("messages_not_owner_mark_without_known_owner", "not_owner_mark_without_known_owner",
     _one_message(one("From", _p("a1", False)), many("To", [_p("b1")]))),
    ("messages_app_notice_without_direction", "app_notice_without_direction",
     _one_message(one("From", _p(None, name="System Message")), members=(_p("me-1", True),))),
    ("messages_direction_only_in_status", "direction_only_in_status",
     _one_message(*_FROM_TO, field("Status", "Received"))),
    ("calls_direction_columns_disagree", "call_sides_disagree",
     _one_call(field("Direction", "Outgoing"), field("Type", "Incoming"),
               many("Parties", [_p("a1", None, "From"), _p("b1", None, "To")]))),
    ("calls_owner_marks_disagree", "call_sides_disagree",
     _one_call(field("Direction", "Outgoing"),
               many("Parties", [_p("a1", True, "From"), _p("b1", True, "To")]))),
    ("calls_one_party_both_sides", "call_sides_disagree",
     _one_call(field("Direction", "Incoming"),
               many("Parties", [_p("a1", None, "From"), _p("a1", None, "To")]))),
    ("calls_direction_disagrees_with_owner_marks", "call_sides_disagree",
     _one_call(field("Direction", "Incoming"),
               many("Parties", [_p("a1", True, "From"), _p("b1", None, "To")]))),
    ("calls_party_unattributed", "call_party_unattributed",
     _one_call(many("Parties", [_p("a1", None, "General"), _p("b1", None, "General")]))),
]  # fmt: skip


@pytest.mark.parametrize(("counter", "flag", "models"), COUNTERS,
                         ids=[f"{c}-{i}" for i, (c, _f, _m) in enumerate(COUNTERS)])  # fmt: skip
def test_each_counter_shows_on_the_attention_line_and_lists_its_record(
    tmp_path, counter, flag, models
):
    """Overseer on #325: a record held with no side that nobody can find is a silent loss.
    Each counter of the tables shows with its count, and the record is listed to open."""
    conn, payload = _import(write_package(tmp_path / "one.ufdr", report_xml(models)))
    assert payload["counts"][counter] == 1
    summary = coverage.summary(conn, "u1")
    assert summary is not None
    lines = {i.code: i for i in summary.items}
    line = lines[counter]
    assert line.plain.endswith(": 1.") and line.level in ("attention", "info")
    if counter == "calls_direction_columns_disagree":
        assert line.level == "info"  # its values are listed with the direction values not read
    else:
        assert line.level == "attention"
    listed = lines[flag]
    assert listed.level == "attention" and len(listed.locators) == 1
    assert " 1 record " in listed.plain  # "In Chat, 1 record has ..."


# ------------------------------------------------------------ Claude review round 1 on #325


def _check(path: Path) -> None:
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_an_incoming_call_with_a_status_not_read_keeps_its_sides(tmp_path):
    """Row C1 needs two columns that disagree: 'Established (Wi-Fi)' beside Incoming is a
    status the mapper does not read, so the call keeps its sides."""
    parties = many("Parties", [_p("b1", False, "From"), _p("me", True, "To")])
    status = field("Status", "Established (Wi-Fi)")
    models = _one_call(field("Direction", "Incoming"), status, parties)
    path = write_package(tmp_path / "c.ufdr", report_xml(models))
    conn, payload = _import(path)
    (got,) = _calls(conn).values()
    assert got[1:] == ("b1", "me")
    assert "calls_direction_columns_disagree" not in payload["counts"]
    _check(path)


def test_a_to_of_only_the_owners_mark_is_r_in_every_reader(tmp_path):
    """Row M5: Sent by Status with no mark on the sender and a To that is only the owner's
    mark. The importer stores no side; ufdr-check reads the same R."""
    models = _one_message(one("From", _p("a1")), many("To", [_p(None, True)]),
                          field("Status", "Sent"))  # fmt: skip
    path = write_package(tmp_path / "m5.ufdr", report_xml(models))
    conn, _payload = _import(path)
    assert list(_messages(conn).values()) == [("unknown", None, [])]
    _check(path)


def test_a_status_sent_from_an_owner_marked_elsewhere_is_settled_and_not_a_difference(tmp_path):
    """Row M7 settled by a mark on another record: ufdr-check, which reads only the owner's
    UserAccounts, does not call it a difference."""
    me = "me-7"
    msgs = [
        model("Chat", field("Source", APP), field("Id", "a"),
              many("Messages", [model("InstantMessage", one("From", _p(me, True)),
                                      many("To", [_p("jo")]), field("Body", "marked"),
                                      ts_field("TimeStamp", T), id="ma")], "InstantMessage"),
              id="ca"),
        model("Chat", field("Source", APP), field("Id", "b"),
              many("Messages", [model("InstantMessage", one("From", _p(me)),
                                      many("To", [_p("jo")]), field("Body", "status"),
                                      field("Status", "Sent"), ts_field("TimeStamp", T),
                                      id="mb")], "InstantMessage"),
              id="cb"),
    ]  # fmt: skip
    path = write_package(tmp_path / "m7.ufdr", report_xml({"Chat": msgs}))
    conn, _payload = _import(path)
    assert _by_body(conn)["status"] == ("outgoing", me, ["jo"])
    _check(path)


def test_one_number_written_two_ways_is_one_party_in_ufdr_check(tmp_path):
    """Row M3 on the phone's own messaging: '+19195550100' and '9195550100' are one number,
    for the importer and for ufdr-check alike."""
    sms = [model("SMS", field("Source", "SMS"), one("From", _p("+19195550100")),
                 many("To", [_p("9195550100")]), field("Body", "self"),
                 ts_field("TimeStamp", T), id="s3")]  # fmt: skip
    path = write_package(tmp_path / "m3.ufdr", report_xml({"SMS": sms}))
    conn, payload = _import(path)
    assert list(_messages(conn).values()) == [("unknown", None, [])]
    assert payload["counts"]["messages_sender_also_receiver"] == 1
    _check(path)


def test_the_owners_unmarked_email_on_imessage_is_not_marked_not_the_owner(tmp_path):
    """The owner writes iMessages from an Apple ID e-mail and from the number marked as theirs:
    another owner id is no "no" on the phone's own messaging, so a stated Outgoing stays."""
    msg = model("InstantMessage", one("From", _p("me@example.com")),
                many("To", [_p("+15550100002")]), field("Body", "from my e-mail"),
                field("Folder", "Sent"), ts_field("TimeStamp", T), id="ie")  # fmt: skip
    chat = model("Chat", field("Source", "iMessage"), field("Id", "ie"),
                 many("Participants", [_p("+15550100001", True), _p("+15550100002")]),
                 many("Messages", [msg], "InstantMessage"), id="cie")  # fmt: skip
    path = write_package(tmp_path / "ie.ufdr", report_xml({"Chat": [chat]}))
    conn, payload = _import(path)
    (got,) = _messages(conn).values()
    assert got[:2] == ("outgoing", "me@example.com")
    assert "messages_direction_disagrees_with_owner_marks" not in payload["counts"]
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == "outgoing"
    _check(path)


def test_a_message_held_twice_is_dropped_when_its_direction_waits_on_the_owner(tmp_path):
    """iOS shape (one GUID in two chats) with a direction settled only once every record is
    read (row M7): the copies are compared on what each states, so one is dropped."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000325"

    def copy(key: str, ts: str) -> str:
        msg = model("InstantMessage", field("Source", "Native Messages"),
                    one("From", _p("+15550100001")), many("To", [_p("+15550100002")]),
                    field("Body", "twice"), field("Identifier", guid),
                    ts_field("TimeStamp", ts), field("Type", "IMessage"),
                    field("Status", "Sent"), id=f"h{key}")  # fmt: skip
        return model("Chat", field("Source", "Native Messages"), field("Id", key),
                     many("Messages", [msg], "InstantMessage"), id=f"ch{key}")  # fmt: skip

    marked = model("Chat", field("Source", "Native Messages"), field("Id", "own"),
                   many("Messages", [model("InstantMessage", field("Source", "Native Messages"),
                                           one("From", _p("+15550100001", True)),
                                           many("To", [_p("+15550100003")]),
                                           field("Body", "marked"), field("Folder", "Sent"),
                                           ts_field("TimeStamp", T), id="hm")],
                        "InstantMessage"), id="chm")  # fmt: skip
    path = write_package(tmp_path / "h.ufdr", report_xml({"Chat": [
        copy("+15550100002", "2022-11-08T19:13:49.316+00:00"),
        copy("x", "2022-11-08T19:13:49.416+00:00"), marked]}))  # fmt: skip
    conn, payload = _import(path)
    assert payload["ufdr"]["held_twice"] == {"Chat[2]/Messages[1]": "Chat[1]/Messages[1]"}
    assert _by_body(conn)["twice"][0] == "outgoing"
    _check(path)


def test_a_top_level_sms_naming_no_app_compares_numbers_as_sms(tmp_path):
    """A top-level SMS with no Source is read as SMS: one number written two ways is M3, and
    it is listed under sender_also_receiver."""
    sms = [model("SMS", one("From", _p("+19195550100")), many("To", [_p("9195550100")]),
                 field("Body", "self"), ts_field("TimeStamp", T), id="s7")]  # fmt: skip
    path = write_package(tmp_path / "m3b.ufdr", report_xml({"SMS": sms}))
    conn, payload = _import(path)
    assert list(_messages(conn).values()) == [("unknown", None, [])]
    (table,) = [t for t in payload["tables"] if t["record_type"] == "SMS"]
    assert table["flag_counts"]["sender_also_receiver"] == 1
    _check(path)


# ------------------------------------------------------------ Claude review round 2 on #325


def test_a_second_from_marked_the_owners_does_not_make_the_first_froms_message_outgoing(
    tmp_path,
):
    """Another From's mark is another identifier's. Two Froms naming two people: neither is taken
    for the sender (row M1')."""
    models = _one_message(many("From", [_p("sam-id"), _p("me-id", True)]),
                          members=(_p("sam-id"), _p("me-id", True)))  # fmt: skip
    path = write_package(tmp_path / "two-from.ufdr", report_xml(models))
    conn, _payload = _import(path)
    (got,) = _messages(conn).values()
    assert got[:2] == ("unknown", None)
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == "unknown"


@pytest.mark.parametrize(("direction", "status"), [("Incoming", "Outgoing"), ("In", "Sent")])
def test_ufdr_check_reads_every_direction_word_the_table_names(tmp_path, direction, status):
    """Row M1 with words ufdr-check once did not read: no difference reported."""
    models = _one_message(*_FROM_TO, field("Direction", direction), field("Status", status))
    path = write_package(tmp_path / "m1.ufdr", report_xml(models))
    conn, _payload = _import(path)
    assert list(_messages(conn).values()) == [("unknown", None, [])]
    _check(path)


def test_a_status_only_sms_with_no_from_is_grouped_with_its_to(tmp_path):
    """Row M7 on a top-level SMS naming no sender: grouped by its written To, as an outgoing
    text to that number is, not in a thread of its own."""

    def sms(i: int, *extra: str) -> str:
        return model("SMS", field("Source", "SMS"),
                     many("Parties", [_p("+15550100003", None, "To")]), field("Body", f"s{i}"),
                     ts_field("TimeStamp", T), *extra, id=f"st{i}")  # fmt: skip

    path = write_package(tmp_path / "st.ufdr", report_xml({"SMS": [
        sms(1, field("Status", "Sent")), sms(2, field("Status", "Sent")),
        sms(3, field("Folder", "Sent"))]}))  # fmt: skip
    conn, _payload = _import(path)
    threads = {t for (t,) in conn.execute("SELECT thread_id FROM messages")}
    assert len(threads) == 1 and next(iter(threads)).endswith("sms:+15550100003")


# ------------------------------------------------------------ Claude review round 3 on #325


def test_a_settled_sms_moves_to_the_thread_its_direction_gives_wherever_it_sits(tmp_path):
    """Row M7 on a top-level SMS with a written To: once the owner's later mark settles it as
    sent, it is grouped with its To, as an SMS read as sent would be, in either file order."""
    me = "+15550109991"
    sms = [
        model("SMS", field("Source", "SMS"), one("From", _p(me)),
              many("Parties", [_p("+15550100031", None, "To")]), field("Body", "status only"),
              field("Status", "Sent"), ts_field("TimeStamp", T), id="rt1"),
        model("SMS", field("Source", "SMS"), one("From", _p(me, True)),
              many("Parties", [_p("+15550100032", None, "To")]), field("Body", "marked"),
              field("Folder", "Sent"), ts_field("TimeStamp", T), id="rt2"),
    ]  # fmt: skip
    got = []
    for name, records in (("f", sms), ("r", sms[::-1])):
        conn, payload = _import(write_package(tmp_path / f"{name}.ufdr",
                                              report_xml({"SMS": records})))  # fmt: skip
        threads = dict(conn.execute("SELECT body, thread_id FROM messages"))
        stored = {t for (t,) in conn.execute("SELECT id FROM threads")}
        got.append((threads, stored, payload["counts"]["threads"]))
    assert got[0] == got[1]
    threads, stored, n = got[0]
    assert threads["status only"].endswith(":sms:+15550100031")
    assert stored == set(threads.values()) and n == len(stored)  # no empty thread left


def test_a_copy_waiting_on_the_owner_beside_one_stating_its_direction_is_listed(tmp_path):
    """A store SMS saying Folder Sent and its Google Messages copy saying only Status Sent,
    the owner not yet known: not dropped as the same message, but both listed as messages that
    may be held twice, so a count over them holds open."""
    me, jo = ("+15550100001", None, False), ("+15550100002", "Jo", False)

    def text(ident: str | None, *cols: str) -> str:
        return model("InstantMessage", field("Source", "Native Messages"),
                     one("From", _p(me[0])), many("To", [_p(jo[0])]), field("Body", "copy"),
                     field("Identifier", ident), ts_field("TimeStamp", "2022-11-08T19:13:49Z"),
                     field("Type", "Sms"), *cols, id=f"cp{ident or 'store'}")  # fmt: skip

    chats = [model("Chat", field("Source", "Native Messages"), field("Id", "53"),
                   many("Messages", [m], "InstantMessage"), id=f"cc{i}")
             for i, m in enumerate([text("content://sms/48", field("Status", "Sent")),
                                    text(None, field("Folder", "Sent"))])]  # fmt: skip
    conn, payload = _import(write_package(tmp_path / "cp.ufdr", report_xml({"Chat": chats})))
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (2,)
    assert payload["counts"]["messages_that_may_be_held_twice"] == 1
    assert len(payload["numbered_copy_records"]) == 2


def test_another_id_marked_the_owners_sets_no_direction_by_itself(tmp_path):
    """O Other is an inference: a message from an unmarked id, with another member marked the
    owner's and no direction column, is stored unknown (not incoming); beside a stated Sent it
    still disagrees (M4)."""

    def msg(i: int, *cols: str) -> str:
        sides = (one("From", _p("tg-b")), many("To", [_p("tg-c")]))
        return model("InstantMessage", *sides, field("Body", f"o{i}"), ts_field("TimeStamp", T),
                     *cols, id=f"ot{i}")  # fmt: skip

    chat = model("Chat", field("Source", "Telegram"), field("Id", "tg"),
                 many("Participants", [_p("tg-a", True), _p("tg-b"), _p("tg-c")]),
                 many("Messages", [msg(1), msg(2, field("Direction", "Outgoing"))],
                      "InstantMessage"), id="ctg")  # fmt: skip
    path = write_package(tmp_path / "other.ufdr", report_xml({"Chat": [chat]}))
    conn, _payload = _import(path)
    got = _by_body(conn)
    assert got["o1"] == ("unknown", "tg-b", ["tg-c"])  # M14, was M12 incoming
    assert got["o2"] == ("unknown", None, [])  # M4
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[2]"]["direction"] == "unknown"


def test_ufdr_check_holds_an_owner_account_to_its_own_app(tmp_path):
    """A Telegram UserAccount does not make the same number the owner's SMS sender: a
    Status-only SMS from it stays unknown (M7) in the importer and in ufdr-check."""
    me = "+15550100001"
    records = {
        "UserAccount": [model("UserAccount", field("Source", "Telegram"), field("Username", me))],
        "SMS": [model("SMS", field("Source", "SMS"), one("From", _p(me)),
                      many("Parties", [_p("+15550100002", None, "To")]), field("Body", "st"),
                      field("Status", "Sent"), ts_field("TimeStamp", T), id="ua1")],
    }  # fmt: skip
    path = write_package(tmp_path / "ua.ufdr", report_xml(records))
    conn, _payload = _import(path)
    assert _by_body(conn)["st"][0] == "unknown"
    _check(path)


# ------------------------------------------------------------ Claude review round 4 on #325


def test_a_store_sms_and_its_copy_threaded_apart_when_read_are_still_compared(tmp_path):
    """A store SMS saying Folder Sent (threaded by its To) and its content:// copy saying only
    Status Sent from the owner's unmarked number (threaded by that number when read): the copy
    key holds no thread, so the two are compared and listed as messages that may be held
    twice, never kept silently."""
    me = "+15550100001"

    def sms(ident: str | None, *cols: str) -> str:
        return model("SMS", field("Source", "SMS"), one("From", _p(me)),
                     many("Parties", [_p("+15550100002", None, "To")]), field("Body", "twin"),
                     field("Identifier", ident), ts_field("TimeStamp", "2022-11-08T19:13:49Z"),
                     *cols, id=f"tw{ident or 'store'}")  # fmt: skip

    records = [sms("content://sms/48", field("Status", "Sent")), sms(None, field("Folder", "Sent"))]
    conn, payload = _import(write_package(tmp_path / "tw.ufdr", report_xml({"SMS": records})))
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (2,)
    assert payload["counts"]["messages_that_may_be_held_twice"] == 1


def test_a_related_copy_differing_only_in_a_not_the_owner_mark_is_listed(tmp_path):
    """IsPhoneOwner false changes what the table stores (M12), so a RelatedModels copy that
    adds it to the From is not the same record: listed, never matched silently."""

    def chat(cid: str, mark: bool | None, *extra: str) -> str:
        msg = model("InstantMessage", one("From", _p("rx", mark)), many("To", [_p("ry")]),
                    field("Body", "rel"), ts_field("TimeStamp", T), id=f"rm{cid}")  # fmt: skip
        return model("Chat", field("Source", APP), field("Id", "rel"),
                     many("Messages", [msg], "InstantMessage"), *extra, id=f"rc{cid}")  # fmt: skip

    xml = report_xml({"Chat": [chat("a", None, related(chat("b", False)))]})
    path = write_package(tmp_path / "rel.ufdr", xml)
    conn, _payload = _import(path)
    summary = coverage.summary(conn, "u1")
    assert summary is not None
    assert [i.locators for i in summary.items if i.code == "related_copy_unmatched"] == [
        ("Chat[1]/Related[1]/Messages[1]",)
    ]
    _check(path)  # ufdr-check compares the false mark too (Claude review round 10)


@pytest.mark.parametrize(
    "copy_from", [_p("rx", False), _p(None, True)], ids=["marked_not", "mark_only"]
)
def test_a_related_call_copy_differing_only_in_a_mark_is_listed_and_checked(tmp_path, copy_from):
    """A call's RelatedModels copy whose From adds IsPhoneOwner false, or is only the owner's
    mark: listed by the importer, and ufdr-check reads it the same way (no difference)."""

    def call(cid: str, frm: str, *extra: str) -> str:
        return model("Call", field("Source", "Phone"), ts_field("TimeStamp", T),
                     field("Direction", "Incoming"), one("From", frm), many("To", [_p("ry")]),
                     *extra, id=f"rk{cid}")  # fmt: skip

    xml = report_xml({"Call": [call("a", _p("rx"), related(call("b", copy_from)))]})
    path = write_package(tmp_path / "relc.ufdr", xml)
    conn, _payload = _import(path)
    summary = coverage.summary(conn, "u1")
    assert summary is not None
    assert [i.locators for i in summary.items if i.code == "related_copy_unmatched"] == [
        ("Call[1]/Related[1]",)
    ]
    _check(path)


def test_a_quoted_copy_moves_with_its_settled_sms(tmp_path):
    """An AXIOM SMS that only Status says was sent, from the owner's number marked on a later
    hit, quoting Jo: once settled it moves to its To's thread, and the quoted copy with it."""
    sms = [
        [("Sender", "+15550100001"), ("Recipient(s)", "+15550100002"), ("Message", "quoting"),
         ("Message Status", "Sent"), ("Message Date/Time - UTC+00:00 (M/d/yyyy)",
                                       "3/10/2026 3:00:00 PM"),
         ("Quoted Message", "SYNTHETIC Jo's words"), ("Quoted Message Sender", "+15550100002")],
        [("Sender", "+15550100001 (owner)"), ("Recipient(s)", "+15550100003"),
         ("Message", "marked"), ("Message Direction", "Outgoing"),
         ("Message Date/Time - UTC+00:00 (M/d/yyyy)", "3/10/2026 3:05:00 PM")],
    ]  # fmt: skip
    path = write_xml(tmp_path / "q.xml", axiom_report_xml([("Android SMS", sms)]))
    conn = _db()
    AxiomImporter(source_id="a1").import_source(path, conn)
    rows = dict(conn.execute("SELECT body, thread_id FROM messages"))
    assert rows["quoting"].endswith(":sms:+15550100002")
    assert rows["SYNTHETIC Jo's words"] == rows["quoting"]
    used = {t for (t,) in conn.execute("SELECT DISTINCT thread_id FROM messages")}
    assert {t for (t,) in conn.execute("SELECT id FROM threads")} == used


def test_two_sms_to_different_numbers_are_never_dropped_as_one_copy(tmp_path):
    """Claude review round 5 on #325: two SMS waiting on the owner's accounts, the same words
    and time, each with a different role-less party, are two messages."""

    def sms(ident: str | None, other: str) -> str:
        return model("SMS", field("Source", "SMS"), many("Parties", [_p(other)]),
                     field("Body", "ok"), field("Identifier", ident),
                     ts_field("TimeStamp", "2022-11-08T19:13:49Z"), id=f"d{other}")  # fmt: skip

    records = [sms(None, "+15550100002"), sms("content://sms/48", "+15550100003")]
    conn, payload = _import(write_package(tmp_path / "two.ufdr", report_xml({"SMS": records})))
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (2,)
    assert not payload["ufdr"]["held_twice"]


# ------------------------------------------------------------ Claude review round 6 on #325


def test_two_received_sms_to_different_numbers_are_two_messages(tmp_path):
    """Two Status-only received SMS (row M8: no side stored) with different role-less parties,
    the same words and time: never dropped as one copy."""

    def sms(ident: str | None, other: str) -> str:
        return model("SMS", field("Source", "SMS"), many("Parties", [_p(other)]),
                     field("Body", "OK"), field("Identifier", ident), field("Status", "Received"),
                     ts_field("TimeStamp", "2022-11-08T19:13:49Z"), id=f"r{other}")  # fmt: skip

    records = [sms(None, "+15550100002"), sms("content://sms/48", "+15550100003")]
    conn, payload = _import(write_package(tmp_path / "rx.ufdr", report_xml({"SMS": records})))
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (2,)
    assert not payload["ufdr"]["held_twice"]


@pytest.mark.parametrize("account_first", [True, False])
def test_a_sender_marked_not_the_owner_that_an_account_makes_the_owner_has_no_side(
    tmp_path, account_first
):
    """This record marks its sender not the owner's; a UserAccount makes it the owner's. The two
    disagree: no direction and no side, counted and listed, wherever the account sits."""
    msg = model("InstantMessage", one("From", _p("me-u", False)), many("To", [_p("jo-u")]),
                field("Body", "clash"), ts_field("TimeStamp", T), id="cl1")  # fmt: skip
    chat = model("Chat", field("Source", APP), field("Id", "cl"),
                 many("Messages", [msg], "InstantMessage"), id="ccl")  # fmt: skip
    acct = model("UserAccount", field("Source", APP), field("Username", "me-u"))
    records = {"UserAccount": [acct], "Chat": [chat]}
    if not account_first:
        records = {"Chat": [chat], "UserAccount": [acct]}
    path = write_package(tmp_path / "clash.ufdr", report_xml(records))
    conn, payload = _import(path)
    assert _by_body(conn)["clash"] == ("unknown", None, [])
    assert payload["counts"]["messages_owner_marks_disagree"] == 1
    (table,) = [t for t in payload["tables"] if t["record_type"] == "Chat"]
    assert table["flagged_locators"]["owner_marks_disagree"] == ["Chat[1]/Messages[1]"]
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == "unknown"


# ------------------------------------------------------------ Claude review round 7 on #325


@pytest.mark.parametrize(
    ("how", "want"),
    [("none", "unknown"), ("member", "incoming"), ("account", "incoming"),
     ("other_app_account", "unknown"), ("other_chat_mark", "unknown")],
)  # fmt: skip
def test_a_not_the_owner_mark_sets_incoming_only_where_the_owner_is_known(tmp_path, how, want):
    """Overseer on #325: a tool may write IsPhoneOwner false on every party it has not
    identified, so M12 needs the owner known for the app (a member marked the owner's, or a
    UserAccount for the app); else M14, unknown, counted and listed. An owner mark in another
    chat is not enough (Claude review round 8)."""
    members = [_p("wa-x", False), _p("wa-me", True)] if how == "member" else [_p("wa-x", False)]
    msg = model("InstantMessage", one("From", _p("wa-x", False)), field("Body", "m12"),
                ts_field("TimeStamp", T), id="m12")  # fmt: skip
    chat = model("Chat", field("Source", "WhatsApp"), field("Id", "w"),
                 many("Participants", members), many("Messages", [msg], "InstantMessage"),
                 id="cw")  # fmt: skip
    records: dict[str, list[str]] = {"Chat": [chat]}
    if how == "other_chat_mark":  # round 8: an owner mark in another chat names no one here
        other = model("InstantMessage", one("From", _p("wa-y")), one("To", _p(None, True)),
                      field("Body", "elsewhere"), ts_field("TimeStamp", T), id="m2")  # fmt: skip
        records["Chat"].append(model(
            "Chat", field("Source", "WhatsApp"), field("Id", "w2"),
            many("Participants", [_p("wa-me", True), _p("wa-y")]),
            many("Messages", [other], "InstantMessage"), id="cw2"))  # fmt: skip
    if how in ("account", "other_app_account"):
        app = "WhatsApp" if how == "account" else "Telegram"
        records["UserAccount"] = [model("UserAccount", field("Source", app),
                                        field("Username", "wa-me"))]  # fmt: skip
    path = write_package(tmp_path / f"{how}.ufdr", report_xml(records))
    conn, payload = _import(path)
    assert _by_body(conn)["m12"][:2] == (want, "wa-x")
    unnamed = payload["counts"].get("messages_not_owner_mark_without_known_owner", 0)
    assert unnamed == (1 if want == "unknown" else 0)
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == want


def test_a_name_only_sender_takes_no_mark_from_a_second_from(tmp_path):
    """Several Froms and a sender named only by name: only that name's From says whether it is
    the owner's, so a second From marked the owner's does not make the message outgoing."""
    froms = [_p(None, None, name="Alice"), _p("+15550001", True)]
    models = _one_message(many("From", froms), many("To", [_p("b1")]))
    path = write_package(tmp_path / "name.ufdr", report_xml(models))
    conn, _payload = _import(path)
    (got,) = _messages(conn).values()
    assert got[0] != "outgoing"
    _check(path)


def test_a_copy_listing_the_owner_as_a_party_is_still_compared(tmp_path):
    """A store SMS listing the owner's number as a role-less party and its copy that does not:
    the owner is no counterpart, so the two are still compared as copies."""

    def sms(ident: str | None, *parties: str) -> str:
        return model("SMS", field("Source", "SMS"), many("Parties", list(parties)),
                     field("Body", "own"), field("Identifier", ident), field("Folder", "Inbox"),
                     ts_field("TimeStamp", "2022-11-08T19:13:49Z"),
                     id=f"o{ident or 's'}")  # fmt: skip

    records = [sms(None, _p("+15550100001", True), _p("+15550100002")),
               sms("content://sms/48", _p("+15550100002"))]  # fmt: skip
    conn, payload = _import(write_package(tmp_path / "own.ufdr", report_xml({"SMS": records})))
    dropped = len(payload["ufdr"]["held_twice"])
    flagged = payload["counts"].get("messages_that_may_be_held_twice", 0)
    assert dropped + flagged == 1


# ------------------------------------------------------------ Claude review round 9 on #325


@pytest.mark.parametrize("account", [True, False])
@pytest.mark.parametrize("clash_first", [True, False])
def test_a_record_the_phone_contradicts_gives_no_owner_mark(tmp_path, account, clash_first):
    """Row M2: a record marks its sender not the owner's while a UserAccount holds that sender
    as the owner's. Its To marked the owner's must not make that party the owner, so another
    chat's unmarked message from it stays unknown (M14), wherever the two sit. With no such
    account the record agrees with the phone, and its mark counts (M11 there)."""
    clash = model("InstantMessage", one("From", _p("me-x", False)), many("To", [_p("jo-y", True)]),
                  field("Body", "clash"), ts_field("TimeStamp", T), id="m1")  # fmt: skip
    later = model("InstantMessage", one("From", _p("jo-y")), many("To", [_p("ann-z")]),
                  field("Body", "from jo"), ts_field("TimeStamp", T), id="m2")  # fmt: skip
    chats = [
        model(
            "Chat",
            field("Source", APP),
            field("Id", key),
            many("Messages", [m], "InstantMessage"),
            id=f"c{key}",
        )  # fmt: skip
        for key, m in (("a", clash), ("b", later))
    ]
    records: dict[str, list[str]] = {"Chat": chats if clash_first else chats[::-1]}
    if account:
        records["UserAccount"] = [model("UserAccount", field("Source", APP),
                                        field("Username", "me-x"))]  # fmt: skip
    path = write_package(tmp_path / "m2.ufdr", report_xml(records))
    conn, _payload = _import(path)
    got = _by_body(conn)
    if account:
        assert got["clash"] == ("unknown", None, [])
        assert got["from jo"][:2] == ("unknown", "jo-y")
        (dev,) = conn.execute("SELECT device_id FROM accounts WHERE identifier = 'jo-y'").fetchone()
        assert dev is None
    else:
        assert got["clash"][:2] == ("incoming", "me-x")
        assert got["from jo"][:2] == ("outgoing", "jo-y")
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    at = {"clash": "Chat[1]/Messages[1]", "from jo": "Chat[2]/Messages[1]"}
    if not clash_first:
        at = {"clash": "Chat[2]/Messages[1]", "from jo": "Chat[1]/Messages[1]"}
    assert plain[at["from jo"]]["direction"] == got["from jo"][0]
    assert plain[at["clash"]]["direction"] == got["clash"][0]


def test_a_name_only_sender_beside_a_marked_owner_disagrees_with_a_stated_sent(tmp_path):
    """O Other for a sender named only by name: Direction Outgoing while the chat marks another
    member as the owner's is row M4 (unknown, no side), as for a sender with an identifier."""
    models = _one_message(one("From", _p(None, name="Alice")), field("Direction", "Outgoing"),
                          members=(_p("me-1", True), _p(None, name="Alice")))  # fmt: skip
    path = write_package(tmp_path / "other.ufdr", report_xml(models))
    conn, payload = _import(path)
    (got,) = _messages(conn).values()
    assert got == ("unknown", None, [])
    assert payload["counts"]["messages_direction_disagrees_with_owner_marks"] == 1
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == "unknown"


def test_the_import_check_never_accepts_outgoing_for_a_sender_marked_not_the_owner(tmp_path):
    """M12': unknown, with no outgoing alternative even where the sender is marked the owner's
    in another chat: the importer never stores a sender marked not the owner's as sending."""
    msg = model("InstantMessage", one("From", _p("wa-x", False)), many("To", [_p("b-1")]),
                field("Body", "m12x"), ts_field("TimeStamp", T), id="x1")  # fmt: skip
    other = model("InstantMessage", one("From", _p("z-1")), field("Body", "z"),
                  ts_field("TimeStamp", T), id="x2")  # fmt: skip
    chats = [
        model("Chat", field("Source", APP), field("Id", "x"),
              many("Messages", [msg], "InstantMessage"), id="cx"),
        model("Chat", field("Source", APP), field("Id", "y"),
              many("Participants", [_p("wa-x", True), _p("z-1")]),
              many("Messages", [other], "InstantMessage"), id="cy"),
    ]  # fmt: skip
    path = write_package(tmp_path / "alt.ufdr", report_xml({"Chat": chats}))
    conn, _payload = _import(path)
    assert _by_body(conn)["m12x"][0] == "unknown"
    _check(path)
    want = _plain_expectations(path, tmp_path / "plain")["Chat[1]/Messages[1]"]
    assert want["direction"] == "unknown"
    assert "outgoing" not in want.get("alternatives", {})


def test_copies_one_naming_the_owner_and_one_not_are_never_dropped_as_one(tmp_path):
    """One GUID in two chats, its sender marked not the owner's: the chat marking a member the
    owner's makes it incoming (M12), the other leaves it unknown (M12'). The two say different
    things, so neither is dropped, whichever comes first."""
    guid = "FCC6E2AA-C913-4988-9A00-000000000326"

    def copy(key: str, ts: str, members: list[str]) -> str:
        msg = model("InstantMessage", field("Source", "WhatsApp"),
                    one("From", _p("wa-s", False)), many("To", [_p("wa-r")]),
                    field("Body", "held"), field("Identifier", guid),
                    ts_field("TimeStamp", ts), id=f"g{key}")  # fmt: skip
        return model("Chat", field("Source", "WhatsApp"), field("Id", key),
                     many("Participants", members),
                     many("Messages", [msg], "InstantMessage"), id=f"cg{key}")  # fmt: skip

    for first in (True, False):
        named = copy("a", "2022-11-08T19:13:49.316+00:00", [_p("wa-me", True), _p("wa-s")])
        bare = copy("b", "2022-11-08T19:13:49.416+00:00", [_p("wa-s")])
        chats = [named, bare] if first else [bare, named]
        path = write_package(tmp_path / f"g{first}.ufdr", report_xml({"Chat": chats}))
        conn, payload = _import(path)
        assert not payload["ufdr"]["held_twice"]
        assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (2,)
        _check(path)


# ------------------------------------------------------------ Claude review round 10 on #325


def test_two_records_naming_each_others_sender_the_owner_give_no_owner_mark(tmp_path):
    """Each message marks its sender not the owner's and the other's sender the owner's. Judged
    together: each is contradicted by the other's waiting mark (M2), so neither gives a mark,
    and no account is stored as the owner's."""

    def chat(key: str, me: str, them: str) -> str:
        msg = model("InstantMessage", one("From", _p(me, False)), field("Body", key),
                    ts_field("TimeStamp", T), id=f"mm{key}")  # fmt: skip
        return model("Chat", field("Source", APP), field("Id", key),
                     many("Participants", [_p(me, False), _p(them, True)]),
                     many("Messages", [msg], "InstantMessage"), id=f"cm{key}")  # fmt: skip

    path = write_package(
        tmp_path / "mutual.ufdr",
        report_xml({"Chat": [chat("a", "x-1", "y-1"), chat("b", "y-1", "x-1")]}),
    )
    conn, payload = _import(path)
    got = _by_body(conn)
    assert got["a"] == ("unknown", None, []) and got["b"] == ("unknown", None, [])
    assert payload["counts"]["messages_owner_marks_disagree"] == 2
    assert conn.execute("SELECT COUNT(*) FROM accounts WHERE device_id IS NOT NULL").fetchone() == (
        0,
    )
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == "unknown"
    assert plain["Chat[2]/Messages[1]"]["direction"] == "unknown"


@pytest.mark.parametrize("account", [False, True])
def test_an_incoming_call_from_the_owner_stays_c5_with_no_side(tmp_path, account):
    """Overseer on #325: a True mark is a statement, so an Incoming call whose From is marked
    the owner's (the public a13 Wickr rows) is C5, no side, with or without a UserAccount,
    while a False mark alone needs the owner known for the app."""
    records: dict[str, list[str]] = {"Call": [model(
        "Call", field("Source", "Wickr"), ts_field("TimeStamp", T), field("Direction", "Incoming"),
        one("From", _p("wk-me", True)), many("To", [_p("wk-jo")]), id="wk1")]}  # fmt: skip
    if account:
        records["UserAccount"] = [model("UserAccount", field("Source", "Wickr"),
                                        field("Username", "wk-me"))]  # fmt: skip
    path = write_package(tmp_path / "wickr.ufdr", report_xml(records))
    conn, payload = _import(path)
    assert _calls(conn)["Call[1]"] == ("unknown", None, None)
    assert payload["counts"]["calls_direction_disagrees_with_owner_marks"] == 1
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Call[1]"]["direction"] == "unknown"
    assert plain["Call[1]"]["party"] == {"caller": None, "callee": None}


# ------------------------------------------------------------ Claude review round 11 on #325


def test_a_waiting_sms_and_one_from_another_number_are_never_listed_as_copies(tmp_path):
    """Same body and second, one SMS stating Inbox from one number, one Google Messages row
    with no direction from another: the parties differ, so neither is listed as possibly held
    twice (a count over them holds nothing open)."""
    records = [
        model("SMS", field("Source", "SMS"), one("From", _p("+15550100002")),
              field("Body", "ok"), field("Folder", "Inbox"),
              ts_field("TimeStamp", "2022-11-08T19:13:49Z"), id="w1"),
        model("SMS", field("Source", "SMS"), one("From", _p("+15550100003")),
              field("Body", "ok"), field("Identifier", "content://sms/48"),
              ts_field("TimeStamp", "2022-11-08T19:13:49Z"), id="w2"),
    ]  # fmt: skip
    path = write_package(tmp_path / "two.ufdr", report_xml({"SMS": records}))
    conn, payload = _import(path)
    assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (2,)
    assert "messages_that_may_be_held_twice" not in payload["counts"]
    assert not payload["ufdr"]["held_twice"]
    _check(path)


def test_a_related_chat_copy_differing_only_in_a_members_mark_is_listed_and_checked(tmp_path):
    """A chat's RelatedModels copy whose member adds IsPhoneOwner false: the importer lists it,
    and ufdr-check reads the chat the same way (no difference)."""

    def chat(cid: str, mark: bool | None, *extra: str) -> str:
        msg = model("InstantMessage", one("From", _p("rx")), many("To", [_p("ry")]),
                    field("Body", "relm"), ts_field("TimeStamp", T), id=f"rq{cid}")  # fmt: skip
        return model("Chat", field("Source", APP), field("Id", "relm"),
                     many("Participants", [_p("rx", mark), _p("ry")]),
                     many("Messages", [msg], "InstantMessage"), *extra, id=f"rd{cid}")  # fmt: skip

    path = write_package(
        tmp_path / "relm.ufdr", report_xml({"Chat": [chat("a", None, related(chat("b", False)))]})
    )
    conn, _payload = _import(path)
    summary = coverage.summary(conn, "u1")
    assert summary is not None
    assert [i.locators for i in summary.items if i.code == "related_copy_unmatched"] == [
        ("Chat[1]/Related[1]/Messages[1]",)
    ]
    _check(path)


def test_an_owner_mark_on_a_party_naming_no_one_names_the_owner_in_every_reader(tmp_path):
    """M12: a Parties model of only IsPhoneOwner true names the owner for the record, so the
    sender marked false is not the owner's: incoming, in the importer, ufdr-check and the
    import check alike."""
    models = _one_message(one("From", _p("rx", False)), many("To", [_p("ry")]),
                          many("Parties", [_p(None, True)]))  # fmt: skip
    path = write_package(tmp_path / "mark.ufdr", report_xml(models))
    conn, _payload = _import(path)
    assert _by_body(conn)["one"] == ("incoming", "rx", ["ry"])
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == "incoming"


# ------------------------------------------------------------ Claude review round 12 on #325


@pytest.mark.parametrize("mutual", [False, True])
def test_a_name_only_sender_the_owner_by_another_record_is_no_difference(tmp_path, mutual):
    """A name-only sender marked not the owner's here and the owner's on another record (or
    each of two such records naming the other's sender): the importer may settle it as M2;
    ufdr-check leaves its sides and direction unchecked rather than report a difference."""
    msgs = [model("InstantMessage", one("From", _p(None, False, name="Bob")),
                  many("To", [_p("me-9", True)]), field("Body", "n1"), ts_field("TimeStamp", T),
                  id="n1")]  # fmt: skip
    if mutual:
        msgs.append(model("InstantMessage", one("From", _p(None, False, name="Al")),
                          many("To", [_p(None, True, name="Bob")]), field("Body", "n2"),
                          ts_field("TimeStamp", T), id="n2"))  # fmt: skip
        msgs[0] = model("InstantMessage", one("From", _p(None, False, name="Bob")),
                        many("To", [_p(None, True, name="Al")]), field("Body", "n1"),
                        ts_field("TimeStamp", T), id="n1")  # fmt: skip
    else:
        msgs.append(model("InstantMessage", one("From", _p(None, True, name="Bob")),
                          many("To", [_p("jo-9")]), field("Direction", "Outgoing"),
                          field("Body", "n2"), ts_field("TimeStamp", T), id="n2"))  # fmt: skip
    chat = model("Chat", field("Source", APP), field("Id", "nm"),
                 many("Messages", msgs, "InstantMessage"), id="cnm")  # fmt: skip
    path = write_package(tmp_path / "nm.ufdr", report_xml({"Chat": [chat]}))
    _import(path)
    _check(path)


def test_a_chat_messages_own_participants_do_not_name_the_owner_in_ufdr_check(tmp_path):
    """A chat message's own Participants are not read for it (its chat's are): an owner mark
    there leaves a sender marked false at M12' in every reader."""
    models = _one_message(one("From", _p("y1", False)), many("Participants", [_p("x1", True)]),
                          members=(_p("y1"), _p("z1")))  # fmt: skip
    path = write_package(tmp_path / "own.ufdr", report_xml(models))
    conn, _payload = _import(path)
    assert _by_body(conn)["one"][0] == "unknown"
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == "unknown"


# ------------------------------------------------------------ Claude review round 13 on #325


def test_copies_waiting_on_the_owner_that_differ_only_in_marks_are_listed(tmp_path):
    """A store SMS whose To carries the owner's mark and its Google Messages copy whose To does
    not: both wait on the owner and settle alike (incoming), but state different marks. Listed
    as possibly held twice, never imported twice silently."""

    def sms(ident: str | None, mark: bool | None) -> str:
        return model("SMS", field("Source", "SMS"), one("From", _p("+15550100002")),
                     many("To", [_p("+15550100001", mark)]), field("Body", "same"),
                     field("Identifier", ident), ts_field("TimeStamp", "2022-11-08T19:13:49Z"),
                     id=f"s{ident or 'x'}")  # fmt: skip

    path = write_package(
        tmp_path / "q.ufdr", report_xml({"SMS": [sms(None, True), sms("content://sms/48", None)]})
    )
    conn, payload = _import(path)
    assert {v[0] for v in _messages(conn).values()} == {"incoming"}
    dropped = len(payload["ufdr"]["held_twice"])
    flagged = payload["counts"].get("messages_that_may_be_held_twice", 0)
    assert dropped + flagged == 1
    _check(path)


# ------------------------------------------------------------ Claude review round 14 on #325


@pytest.mark.parametrize("status", [None, "Received"])
def test_a_known_owner_receiver_settles_a_received_status_as_without_one(tmp_path, status):
    """M8: Status Received alone, From b1 To a UserAccount's id: the receiver is a known owner
    account, so it is incoming, as the same record with no Status is (M13)."""
    parts = [one("From", _p("b1")), many("To", [_p("me-acct")])]
    if status:
        parts.append(field("Status", status))
    records = _one_message(*parts)
    records["UserAccount"] = [model("UserAccount", field("Source", APP),
                                    field("Username", "me-acct"))]  # fmt: skip
    path = write_package(tmp_path / "m8.ufdr", report_xml(records))
    conn, _payload = _import(path)
    assert _by_body(conn)["one"] == ("incoming", "b1", ["me-acct"])
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == "incoming"


def test_a_received_status_and_a_not_the_owner_mark_with_no_owner_known_stay_unknown(tmp_path):
    """M8 with M12's ruling: Status Received alone and a sender marked false, with no owner
    known for the app, corroborate nothing: unknown, counted and listed."""
    path = write_package(tmp_path / "m8n.ufdr", report_xml(_one_message(
        one("From", _p("b1", False)), many("To", [_p("c1", False)]),
        field("Status", "Received"))))  # fmt: skip
    conn, payload = _import(path)
    assert _by_body(conn)["one"][0] == "unknown"
    assert payload["counts"]["messages_direction_only_in_status"] == 1
    (table,) = [t for t in payload["tables"] if t["record_type"] == "Chat"]
    assert table["flagged_locators"]["direction_only_in_status"] == ["Chat[1]/Messages[1]"]
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == "unknown"


def test_a_name_only_chat_member_marked_the_owner_names_the_owner_in_ufdr_check(tmp_path):
    """M12: a chat member with a name and no identifier marked the owner's names the owner, in
    ufdr-check as in the importer."""
    models = _one_message(one("From", _p("x1", False)),
                          members=(_p(None, True, name="Me"), _p("x1", False)))  # fmt: skip
    path = write_package(tmp_path / "nm.ufdr", report_xml(models))
    conn, _payload = _import(path)
    assert _by_body(conn)["one"][0] == "incoming"
    _check(path)


# ------------------------------------------------------------ Claude review round 15 on #325


@pytest.mark.parametrize("account", [False, True])
def test_a_stated_sent_from_a_sender_marked_false_disagrees_only_where_the_owner_is_known(
    tmp_path, account
):
    """M4 with M12's ruling: Direction Outgoing and a From marked false. With no owner known for
    the app the false mark says only "not identified": stored as written (M9). With a
    UserAccount for the app it is a statement: the two disagree, no side (M4)."""
    records = _one_message(one("From", _p("a1", False)), many("To", [_p("b1")]),
                           field("Direction", "Outgoing"))  # fmt: skip
    if account:
        records["UserAccount"] = [model("UserAccount", field("Source", APP),
                                        field("Username", "me-acct"))]  # fmt: skip
    path = write_package(tmp_path / "m4.ufdr", report_xml(records))
    conn, payload = _import(path)
    want = ("unknown", None, []) if account else ("outgoing", "a1", ["b1"])
    assert _by_body(conn)["one"] == want
    counted = payload["counts"].get("messages_direction_disagrees_with_owner_marks", 0)
    assert counted == (1 if account else 0)
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    assert plain["Chat[1]/Messages[1]"]["direction"] == want[0]


# ------------------------------------------- row M11': a notice the app itself put in the chat


def _notice(i: int, ident: str | None, name: str | None, mark: bool | None, *more: str) -> str:
    """A chat of the owner and one other member, holding one record with this sender."""
    msg = model("InstantMessage", one("From", _p(ident, mark, name=name)), *more,
                field("Body", f"n{i}"), ts_field("TimeStamp", T), id=f"nm{i}")  # fmt: skip
    return model("Chat", field("Source", APP), field("Id", f"n{i}"),
                 many("Participants", [_p("own-1", True), _p("bo", False)]),
                 many("Messages", [msg], "InstantMessage"), id=f"nc{i}")  # fmt: skip


NOTICES = [
    # (identifier, name, IsPhoneOwner, other fields, the direction the table gives)
    (None, "System Message", None, [], "unknown"),  # Signal, iOS 15: "You called."
    (None, "System message", None, [], "unknown"),  # Line
    ("System Message", "System Message", False, [], "unknown"),  # WhatsApp: marked not the owner
    ("system", None, None, [], "unknown"),  # GroupMe
    ("system", "GroupMe", False, [], "unknown"),
    ("SYSTEM  MESSAGE", None, None, [], "unknown"),
    # only Status says received: M8 wants a mark saying the same, and a notice's say nothing (M8')
    ("System Message", None, None, [field("Status", "Received")], "unknown"),
    ("System Message", None, False, [field("Status", "Received")], "unknown"),
    (
        "system",
        None,
        None,
        [field("Status", "Received"), many("To", [_p("own-1", True)])],
        "unknown",
    ),
    ("bo", None, False, [field("Status", "Received")], "incoming"),
    # what the source does state is kept
    ("System Message", None, None, [field("Direction", "Incoming")], "incoming"),
    # a person: an account of their own whatever the name, or a name that only holds the word
    ("u-77", "System", None, [], "incoming"),
    ("u-78", "System Message", False, [], "incoming"),
    (None, "System Sam", None, [], "incoming"),
    ("systems", None, None, [], "incoming"),
    ("bo", None, None, [], "incoming"),
]


@pytest.mark.parametrize("batches", [False, True])
def test_an_app_notice_has_no_direction_unless_the_source_states_one(
    tmp_path, monkeypatch, batches
):
    """No person sent "You called.", so the owner's place in the chat does not make it received.
    In one pass, and with the waiting rows stashed in the import's temporary table."""
    if batches:
        monkeypatch.setattr("core.ingest.ufdr.BATCH", 1)
    chats = [_notice(i, a, n, m, *more) for i, (a, n, m, more, _d) in enumerate(NOTICES)]
    path = write_package(tmp_path / "n.ufdr", report_xml({"Chat": chats}))
    conn, payload = _import(path)
    got, want = _by_body(conn), {f"n{i}": c[-1] for i, c in enumerate(NOTICES)}
    assert {b: v[0] for b, v in got.items()} == want
    # the sender the tool wrote is still stored, and the notices are listed to open
    senders = conn.execute("SELECT count(*) FROM messages WHERE sender_account_id IS NULL")
    assert senders.fetchone() == (0,)
    assert payload["counts"]["messages_app_notice_without_direction"] == 6
    (table,) = [t for t in payload["tables"] if t["record_type"] == "Chat"]
    listed = table["flagged_locators"]["app_notice_without_direction"]
    assert listed == [f"Chat[{i}]/Messages[1]" for i in range(1, 7)]
    _check(path)
    plain = _plain_expectations(path, tmp_path / "plain")
    for i, d in enumerate(want.values(), 1):
        row = plain[f"Chat[{i}]/Messages[1]"]
        assert (row["direction"], row.get("alternatives")) == (d, None)


def test_a_notice_marked_the_owners_stays_m11(tmp_path):
    """The mark says who sent it, so the row above M11' decides."""
    chat = _notice(0, "System Message", None, True)
    path = write_package(tmp_path / "o.ufdr", report_xml({"Chat": [chat]}))
    conn, _payload = _import(path)
    assert _by_body(conn)["n0"][0] == "outgoing"
    _check(path)


@pytest.mark.parametrize("sender", ["System Message", "bo"])
def test_ufdr_check_catches_a_notice_stored_as_received(tmp_path, monkeypatch, sender):
    """A planted fault: with the importer's rule turned off, ufdr-check says so, and only on
    the notice."""
    monkeypatch.setattr("core.ingest.cellebrite_common.app_notice", lambda _s: False)
    path = write_package(
        tmp_path / "f.ufdr", report_xml({"Chat": [_notice(0, sender, None, None)]})
    )
    assert (ufdr_check.run(path).shareable["differences"] > 0) == (sender == "System Message")


@pytest.mark.parametrize("sender", ["System Message", "bo"])
def test_ufdr_check_catches_a_notice_received_by_status_alone(tmp_path, monkeypatch, sender):
    """The same planted fault where only Status says received (M8')."""
    monkeypatch.setattr("core.ingest.cellebrite_common.app_notice", lambda _s: False)
    chat = _notice(0, sender, None, False, field("Status", "Received"))
    path = write_package(tmp_path / "s.ufdr", report_xml({"Chat": [chat]}))
    assert (ufdr_check.run(path).shareable["differences"] > 0) == (sender == "System Message")


def test_an_axiom_sms_from_the_system_has_no_direction(tmp_path):
    """The AXIOM reader takes the same row (shared mapper)."""
    hits = [
        [("Sender", who), ("Recipient(s)", "+15550100001 (owner)"), ("Message", body),
         ("Message Date/Time - UTC+00:00 (M/d/yyyy)", "3/10/2026 3:00:00 PM")]
        for who, body in (("System Message", "n"), ("+15550100002", "p"))
    ]  # fmt: skip
    path = write_xml(tmp_path / "n.xml", axiom_report_xml([("Android SMS", hits)]))
    conn = _db()
    AxiomImporter(source_id="a1").import_source(path, conn)
    got = dict(conn.execute("SELECT body, direction FROM messages"))
    assert got == {"n": "unknown", "p": "incoming"}


# ---------------------------------------------------------------- a call's Status "Unknown"

ME, OTHER = "ig-me", "ig-x"
_STATUS_UNKNOWN = [
    # Direction, Type, Status, length, the owner is the caller -> direction, caller, callee
    ("Incoming", None, "Unknown", "00:01:38", False, ("incoming", OTHER, ME)),
    ("Incoming", None, "Unknown", "00:00:00", False, ("incoming", OTHER, ME)),  # any length
    ("Incoming", None, "Unknown", None, False, ("incoming", OTHER, ME)),
    ("Incoming", None, None, None, False, ("incoming", OTHER, ME)),  # a blank one: the same
    ("Outgoing", None, "Unknown", None, True, ("outgoing", ME, OTHER)),
    ("Missed", None, "Unknown", None, False, ("missed", OTHER, ME)),
    (None, "Incoming", "Unknown", None, False, ("incoming", OTHER, ME)),
    # the marks still have their say: the owner as the caller of an incoming call (C5), and as
    # the callee of an outgoing one (C6)
    ("Incoming", None, "Unknown", "00:01:38", True, ("unknown", None, None)),
    ("Outgoing", None, "Unknown", None, False, ("unknown", None, None)),
    # nothing states a direction: the caller and callee as written, no direction
    (None, None, "Unknown", None, False, ("unknown", OTHER, ME)),
    ("Unknown", None, "Unknown", None, False, ("unknown", OTHER, ME)),
    # every other Status keeps its say
    ("Incoming", None, "Missed", None, False, ("missed", OTHER, ME)),
    ("Incoming", None, "Rejected", None, False, ("missed", OTHER, ME)),
    ("Incoming", None, "Blocked", None, False, ("unknown", OTHER, ME)),
    ("Incoming", None, "Voicemail", None, False, ("unknown", OTHER, ME)),
    ("Incoming", None, "Cancelled", None, False, ("unknown", OTHER, ME)),
    ("Incoming", None, "Unknown error", None, False, ("unknown", OTHER, ME)),
    ("Incoming", None, "Outgoing", None, False, ("unknown", None, None)),  # C1
    ("Incoming", "Outgoing", "Unknown", None, False, ("unknown", None, None)),  # C1
    ("Incoming", "Missed", "Unknown", None, False, ("missed", OTHER, ME)),
    ("Incoming", "Unknown", "Unknown", None, False, ("unknown", OTHER, ME)),  # a Type: as before
]


def _status_unknown_package(path: Path) -> Path:
    calls = []
    for n, (direction, kind, status, length, mine, _want) in enumerate(_STATUS_UNKNOWN):
        caller, callee = ((ME, True), (OTHER, False)) if mine else ((OTHER, False), (ME, True))
        calls.append(
            model(
                "Call",
                field("Source", "Instagram"),
                ts_field("TimeStamp", T),
                field("Direction", direction),
                field("Type", kind),
                field("Status", status),
                field("Duration", length, "TimeSpan"),
                many("Parties", [_p(*caller, "From"), _p(*callee, "To")]),
                id=f"su{n}",
            )
        )
    return write_package(path, report_xml({"Call": calls}))


def test_a_status_of_unknown_leaves_the_stated_direction_in_all_three_readers(tmp_path):
    path = _status_unknown_package(tmp_path / "su.ufdr")
    conn, payload = _import(path)
    want = {f"Call[{n}]": row[-1] for n, row in enumerate(_STATUS_UNKNOWN, 1)}
    assert _calls(conn) == want
    assert "Unknown error" in payload["unmapped_direction_values"]
    assert payload["counts"]["incoming_calls_status_not_read"] == 3
    expected = _plain_expectations(path, tmp_path / "plain")
    assert {k: expected[k]["direction"] for k in want} == {k: v[0] for k, v in want.items()}
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_ufdr_check_catches_a_status_of_unknown_that_clears_the_direction(tmp_path, monkeypatch):
    from core.ingest import cellebrite_common

    monkeypatch.setattr(cellebrite_common, "_says_nothing", lambda field, value: False)
    path = _status_unknown_package(tmp_path / "su.ufdr")
    assert ufdr_check.run(path).shareable["differences"] > 0


# a second Direction, Type or Status on the call, beside Direction Incoming -> direction stored
_WRITTEN_TWICE = [
    ("Status", "Outgoing", "unknown"),
    ("Status", "Missed", "missed"),
    ("Status", "Rejected", "missed"),
    ("Status", "Blocked", "unknown"),
    ("Status", "Voicemail", "unknown"),
    ("Status", "Cancelled", "unknown"),  # every Status counts, read or not
    ("Status", "Established", "incoming"),
    ("Status", "Unknown", "incoming"),
    ("Type", "Outgoing", "unknown"),
    ("Type", "Missed", "missed"),
    ("Type", "Blocked", "unknown"),
    ("Type", "Phone", "incoming"),  # no word about direction
    ("Type", "Cellular call", "incoming"),
    ("Type", "Cancelled", "unknown"),  # a word not read counts in a second Type too
    ("Type", "Busy", "unknown"),
    ("Type", "Failed", "unknown"),
    ("Type", "Hung up", "unknown"),
    ("Type", "Unknown", "unknown"),  # as in a first Type
    ("Direction", "Outgoing", "unknown"),
    ("Direction", "Missed", "missed"),
    ("Direction", "Cancelled", "unknown"),
]


def _written_twice_package(path: Path) -> Path:
    calls = [
        model(
            "Call",
            field("Source", "Instagram"),
            ts_field("TimeStamp", T),
            field("Direction", "Incoming"),
            field("Type", "Voice"),
            field("Status", first),
            field(name, second),
            many("Parties", [_p(OTHER, False, "From"), _p(ME, True, "To")]),
            id=f"tw{n}-{first}",
        )
        for first in ("Unknown", "")
        for n, (name, second, _want) in enumerate(_WRITTEN_TWICE)
    ]
    return write_package(path, report_xml({"Call": calls}))


def test_no_direction_type_or_status_hides_a_second_one_in_all_three_readers(tmp_path):
    path = _written_twice_package(tmp_path / "tw.ufdr")
    conn, _payload = _import(path)
    want = {f"Call[{n}]": w for n, (_f, _v, w) in enumerate(_WRITTEN_TWICE * 2, 1)}
    assert {k: v[0] for k, v in _calls(conn).items()} == want
    expected = _plain_expectations(path, tmp_path / "plain")
    assert {k: expected[k]["direction"] for k in want} == want
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_ufdr_check_catches_a_second_status_left_unread(tmp_path, monkeypatch):
    from core.ingest import cellebrite_common

    def first_only(row):
        said = [(f, row.text(f)) for f in ("direction", "type", "status")]
        return [v for f, v in said if v and v not in ("Voice", "Unknown")]

    monkeypatch.setattr(cellebrite_common, "_direction_values", first_only)
    path = _written_twice_package(tmp_path / "tw.ufdr")
    assert ufdr_check.run(path).shareable["differences"] > 0


def test_a_received_status_beside_the_owner_among_the_chats_members_is_no_difference(tmp_path):
    """No To written: the chat's other member, marked the owner's, receives it (row M8's other
    side); ufdr-check reads the members too."""
    msg = _one_message(one("From", _p("a1")), field("Status", "Received"),
                       members=(_p("a1"), _p("me-1", True)))  # fmt: skip
    path = write_package(tmp_path / "member.ufdr", report_xml(msg))
    conn, _payload = _import(path)
    (got,) = _messages(conn).values()
    assert got == ("incoming", "a1", ["me-1"])
    _check(path)

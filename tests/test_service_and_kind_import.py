"""A message's service and a call's kind as the Cellebrite UFDR, Cellebrite Excel and AXIOM
importers store them (contracts and schema 0.10.0): only what a column of the record itself
states, else no row. For a UFDR the same expectation, written here, is also held against
ufdr-check and the import check's rules, which each read the package on their own."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core.db import apply_schema
from core.ingest import coverage, ufdr, ufdr_check
from core.ingest.axiom import AxiomImporter
from core.ingest.cellebrite_excel import CellebriteExcelImporter
from core.ingest.ufdr import UfdrImporter
from eval.synthetic.axiom import report_xml as axiom_report_xml
from eval.synthetic.axiom import write_xml
from eval.synthetic.ufdr import (
    field,
    many,
    model,
    one,
    party,
    related,
    report_xml,
    ts_field,
    write_package,
)
from eval.synthetic.xlsx import write_xlsx
from eval.validation import import_check, import_rules

T = "2026-03-05T21:31:00.000-05:00"
OWNER = ("+15550100001", None, True)
JO = ("+15550100002", "Jo", False)
NATIVE = "Native Messages"


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys = ON")
    apply_schema(conn)
    return conn


def _msg(mid: str, kind: str | None, *tail: str, app: str | None = NATIVE, body: str = "hi",
         type_: str = "InstantMessage") -> str:  # fmt: skip
    return model(
        type_,
        field("Source", app),
        one("From", party(*JO)),
        many("To", [party(*OWNER)]),
        field("Body", body),
        ts_field("TimeStamp", T),
        field("Type", kind),
        *tail,
        id=mid,
    )


def _chat(*messages: str, key: str = "k1", app: str = NATIVE) -> str:
    return model(
        "Chat",
        field("Source", app),
        field("Id", key),
        many("Participants", [party(*OWNER), party(*JO)]),
        many("Messages", messages, "InstantMessage"),
    )


def _call(cid: str, app: str | None = None, **fields: str | None) -> str:
    return model(
        "Call",
        field("Source", app),
        many("Parties", [party(*JO)]),
        ts_field("TimeStamp", T),
        *(field(k, v) for k, v in fields.items()),
        id=cid,
    )


def _ufdr(path: Path, **models: list[str]) -> Path:
    return write_package(path, report_xml(models))


def _import(path: Path, importer=UfdrImporter) -> tuple[sqlite3.Connection, dict]:
    conn = _db()
    importer(source_id="s").import_source(path, conn)
    (payload,) = conn.execute("SELECT payload_json FROM source_coverage").fetchone()
    return conn, json.loads(payload)


def _services(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    return {
        mid.removeprefix("msg:s:"): (s, raw)
        for mid, s, raw in conn.execute("SELECT message_id, service, raw FROM message_services")
    }


def _kinds(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    return {
        cid.removeprefix("call:s:"): (k, raw)
        for cid, k, raw in conn.execute("SELECT call_id, kind, raw FROM call_kinds")
    }


def _codes(conn: sqlite3.Connection) -> dict[str, tuple[str, ...]]:
    s = coverage.summary(conn, "s")
    assert s is not None
    return {i.code: i.locators for i in s.items}


# ---------------------------------------------------------------- a UFDR message's Type

TYPES = [  # Type as written, the service stored; the first five as Reader 7.48 writes them
    ("Sms", "sms"),
    ("Mms", "mms"),
    ("IMessage", "imessage"),
    ("AppMessage", None),
    (None, None),
    ("RCS", "rcs"),
    ("i-Message", "imessage"),
    ("SMS/MMS", None),
    ("Text", None),
]


@pytest.fixture(scope="module")
def typed(tmp_path_factory) -> Path:
    msgs = [_msg(f"m{i}", kind, body=f"text {i}") for i, (kind, _s) in enumerate(TYPES)]
    return _ufdr(tmp_path_factory.mktemp("typed") / "t.ufdr", Chat=[_chat(*msgs)])


def test_a_ufdr_messages_type_gives_its_service_and_nothing_else_does(typed):
    conn, payload = _import(typed)
    want = {
        f"Chat[1]/Messages[{i}]": (s, kind) for i, (kind, s) in enumerate(TYPES, 1) if s is not None
    }
    assert _services(conn) == want
    assert payload["counts"]["messages_with_service"] == len(want)
    # a phone's own message whose Type is not a service is listed, never read as one
    listed = _codes(conn)["service_not_read"]
    assert listed == ("Chat[1]/Messages[4]", "Chat[1]/Messages[8]", "Chat[1]/Messages[9]")


def test_the_two_checks_read_the_same_services_on_their_own(typed, tmp_path):
    plain = import_check.plain_dump(typed, tmp_path / "plain")
    got = {r["locator"]: import_rules.service(r) for r in plain.full["messages"]}
    assert got == {f"Chat[1]/Messages[{i}]": s for i, (_k, s) in enumerate(TYPES, 1)}
    d = ufdr_check.run(typed).shareable
    (c,) = [c for c in d["checks"] if c["check"] == "service"]
    assert (c["compared"], c["differ"]) == (len(TYPES), 0)


def test_a_chat_apps_type_is_not_listed_as_a_service_not_read(tmp_path):
    chat = _chat(_msg("m1", "AppMessage", app="WhatsApp"), app="WhatsApp")
    conn, _p = _import(_ufdr(tmp_path / "wa.ufdr", Chat=[chat]))
    assert not _services(conn) and "service_not_read" not in _codes(conn)


def test_a_standalone_sms_model_without_a_type_states_no_service(tmp_path):
    """The model's own name is the package's category, not the record's word: old packages may
    file an iMessage there, so nothing is read from it."""
    path = _ufdr(
        tmp_path / "sms.ufdr",
        SMS=[_msg("a", None, type_="SMS"), _msg("b", "Sms", type_="SMS", body="other")],
    )
    conn, _p = _import(path)
    assert _services(conn) == {"SMS[2]": ("sms", "Sms")}
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_an_embedded_original_keeps_its_own_type_never_its_carriers(tmp_path):
    inner = model("InstantMessage", one("From", party(*JO)), field("Body", "old"))
    carrier = _msg("m1", "IMessage", many("EmbeddedInstantMessage", [inner], "InstantMessage"))
    conn, _p = _import(_ufdr(tmp_path / "e.ufdr", Chat=[_chat(carrier)]))
    assert _services(conn) == {"Chat[1]/Messages[1]": ("imessage", "IMessage")}
    assert conn.execute("SELECT count(*) FROM messages").fetchone() == (2,)


def test_services_and_kinds_are_written_across_batches(tmp_path, monkeypatch):
    monkeypatch.setattr(ufdr, "BATCH", 2)
    chats = [
        _chat(*(_msg(f"{c}{i}", "Sms", body=f"{c} {i}") for i in range(3)), key=c, app=NATIVE)
        for c in "abc"
    ]
    calls = [_call(f"call{i}", "WhatsApp", VideoCall="True") for i in range(5)]
    conn, payload = _import(_ufdr(tmp_path / "b.ufdr", Chat=chats, Call=calls))
    assert len(_services(conn)) == 9 and len(_kinds(conn)) == 5
    assert payload["counts"]["messages_with_service"] == 9
    assert payload["counts"]["calls_with_kind"] == 5


# ---------------------------------------------------------------- held-twice copies


def _pair(tmp_path: Path, first: str | None, second: str | None) -> tuple[sqlite3.Connection, dict]:
    """A store row and its Google Messages copy, two chats with one Id, as Reader 7.48 writes."""
    a = _chat(_msg("m1", first, field("Identifier", "7")))
    b = _chat(_msg("m2", second, field("Identifier", "content://sms/7")))
    path = _ufdr(tmp_path / f"{first}-{second}.ufdr", Chat=[a, b])
    assert ufdr_check.run(path).shareable["differences"] == 0
    return _import(path)


def test_a_dropped_copy_leaves_no_service_behind(tmp_path):
    conn, payload = _pair(tmp_path, "Sms", "Sms")
    assert payload["ufdr"]["held_twice"]
    assert _services(conn) == {"Chat[1]/Messages[1]": ("sms", "Sms")}
    assert payload["counts"]["messages_with_service"] == 1


def test_a_dropped_copy_is_not_counted_among_services_not_read(tmp_path):
    guid = field("Identifier", "0E9A6B1C-1111-2222-3333-444455556666")
    chat = _chat(*(_msg(f"m{i}", "Text", guid) for i in range(3)))
    conn, payload = _import(_ufdr(tmp_path / "three.ufdr", Chat=[chat]))
    assert len(payload["ufdr"]["held_twice"]) == 2
    (table,) = [t for t in payload["tables"] if t["flag_counts"].get("service_not_read")]
    assert table["flag_counts"]["service_not_read"] == 1
    assert _codes(conn)["service_not_read"] == ("Chat[1]/Messages[1]",)


def test_a_copy_stating_another_service_is_kept_and_listed(tmp_path):
    guid = field("Identifier", "0E9A6B1C-1111-2222-3333-444455556666")
    chat = _chat(_msg("m1", "IMessage", guid), _msg("m2", "Sms", guid))
    path = _ufdr(tmp_path / "two.ufdr", Chat=[chat])
    conn, payload = _import(path)
    assert {s for s, _raw in _services(conn).values()} == {"imessage", "sms"}
    assert payload["counts"]["messages_that_may_be_held_twice"] == 1
    assert "may_be_held_twice" in _codes(conn)
    assert ufdr_check.run(path).shareable["differences"] == 0


@pytest.mark.parametrize("types", [(None, "Sms", "IMessage"), ("Sms", None), (None, "Sms")])
def test_a_copy_that_alone_states_a_service_is_kept_and_listed(tmp_path, types):
    """Dropping it would lose the service, or a disagreement (Claude review on #364)."""
    guid = field("Identifier", "0E9A6B1C-1111-2222-3333-444455556666")
    chat = _chat(*(_msg(f"m{i}", t, guid) for i, t in enumerate(types)))
    path = _ufdr(tmp_path / "some.ufdr", Chat=[chat])
    conn, payload = _import(path)
    assert not payload["ufdr"]["held_twice"]
    assert {raw for _s, raw in _services(conn).values()} == {t for t in types if t}
    assert payload["counts"]["messages_that_may_be_held_twice"] == len(types) - 1
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_a_related_copy_stating_another_service_or_kind_is_listed(tmp_path):
    same = _chat(_msg("m1", "IMessage", related(_msg("r1", "IMessage"))))
    other = _chat(_msg("m2", "IMessage", related(_msg("r2", "Sms")), body="b"), key="k2")
    call = model("Call", field("Source", "Signal"), ts_field("TimeStamp", T),
                 field("VideoCall", "True"),
                 related(model("Call", field("Source", "Signal"), ts_field("TimeStamp", T),
                               field("VideoCall", "False"), id="cr")), id="c")  # fmt: skip
    path = _ufdr(tmp_path / "rel.ufdr", Chat=[same, other], Call=[call])
    conn, _p = _import(path)
    s = coverage.summary(conn, "s")
    listed = [loc for i in s.items if i.code == "related_copy_unmatched" for loc in i.locators]
    assert sorted(listed) == ["Call[1]/Related[1]", "Chat[2]/Messages[1]/Related[1]"]


# ---------------------------------------------------------------- a UFDR call

CALLS = [  # app, fields, (kind, raw) stored
    ("WhatsApp", {"Direction": "Incoming", "VideoCall": "True"}, ("video", "True")),
    ("WhatsApp", {"Direction": "Outgoing", "VideoCall": "False"}, ("voice", "False")),
    # an iPhone's own calls and FaceTime write it too; an Android's own calls write nothing
    (None, {"Direction": "Incoming", "VideoCall": "False", "Status": "Missed"}, ("voice", "False")),
    (None, {"Direction": "Incoming", "Status": "Established"}, None),
    ("Signal", {"Direction": "Incoming", "VideoCall": "Unknown"}, None),
    # a call tied to no app: False is written on every one, so it says nothing; True does
    ("Unspecified App Call", {"Direction": "Incoming", "VideoCall": "False"}, None),
    ("Unspecified App Call", {"Direction": "Incoming", "VideoCall": "True"}, ("video", "True")),
    # an Android call log's voicemail row, as Reader 7.48 writes it on Android 13 and 12
    (None, {"Direction": "Unknown", "Status": "Voicemail"}, ("voicemail", "Voicemail")),
    (None, {"Direction": "Unknown", "Status": "Voicemail", "Type": "VoiceMail"},
     ("voicemail", "VoiceMail")),
    (None, {"Direction": "Unknown", "Status": "Voicemail", "VideoCall": "False"},
     ("voicemail", "Voicemail")),
    # an incoming call sent to voicemail is not a voicemail row
    (None, {"Direction": "Incoming", "Status": "Voicemail"}, None),
    (None, {"Direction": "Outgoing", "Type": "Voice"}, ("voice", "Voice")),
    (None, {"Direction": "Outgoing", "Type": "FaceTime Video"}, ("video", "FaceTime Video")),
    ("FaceTime", {"Direction": "Outgoing", "Type": "FaceTime"}, None),
    (None, {"Direction": "Outgoing", "Type": "Cellular"}, None),
    # two columns that disagree
    ("Signal", {"Direction": "Outgoing", "Type": "Voice", "VideoCall": "True"}, None),
    (None, {"Direction": "Unknown", "Status": "Voicemail", "VideoCall": "True"}, None),
    # a word saying how a call ended: a call sent to voicemail, not one (Claude review on #364)
    (None, {"Direction": "Unknown", "Status": "Voicemail", "Type": "Rejected"}, None),
    (None, {"Status": "Voicemail", "Type": "Declined"}, None),
    (None, {"Status": "Answered", "Type": "Voicemail"}, None),
    (None, {"Status": "Voicemail", "Type": "Cellular"}, ("voicemail", "Voicemail")),
    # a value naming the other kind in words not read whole disagrees; alone it is listed
    ("Signal", {"Direction": "Incoming Video", "VideoCall": "False"}, None),
    ("Signal", {"Type": "Voice", "VideoCall": "Video"}, None),
    ("Signal", {"Type": "Incoming Video"}, None),
    ("Signal", {"Type": "Voice", "Status": "Missed Video Call"}, None),
    ("Signal", {"VideoCall": "False", "Status": "Video"}, None),
    ("Signal", {"Direction": "Incoming", "Status": "Missed Video Call"}, None),
    # a voicemail in other words is neither a voicemail for certain nor a voice call
    (None, {"Direction": "Unknown", "Type": "Visual Voicemail", "VideoCall": "False"}, None),
    (None, {"Direction": "Unknown", "Status": "Voicemail (new)"}, None),
    # an app given only as a service id is not named either (tenth Claude review on #364)
    (None, {"Direction": "Incoming", "VideoCall": "False",
            "ServiceIdentifier": "net.whatsapp.WhatsApp"}, None),
    (None, {"Direction": "Incoming", "VideoCall": "True",
            "ServiceIdentifier": "net.whatsapp.WhatsApp"}, ("video", "True")),
]  # fmt: skip


@pytest.fixture(scope="module")
def called(tmp_path_factory) -> Path:
    calls = [_call(f"c{i}", app, **fields) for i, (app, fields, _k) in enumerate(CALLS)]
    return _ufdr(tmp_path_factory.mktemp("called") / "c.ufdr", Call=calls)


def test_a_ufdr_calls_kind_is_what_its_own_fields_state(called):
    conn, payload = _import(called)
    want = {f"Call[{i}]": k for i, (_a, _f, k) in enumerate(CALLS, 1) if k is not None}
    assert _kinds(conn) == want
    assert payload["counts"]["calls_with_kind"] == len(want)
    codes = _codes(conn)
    at = lambda *ns: tuple(f"Call[{n}]" for n in ns)  # noqa: E731
    assert codes["call_kind_columns_disagree"] == at(16, 17, 22, 23, 25, 26, 28)
    assert codes["call_kind_not_read"] == at(5, 24, 27, 29)


def test_the_two_checks_read_the_same_kinds_on_their_own(called, tmp_path):
    plain = import_check.plain_dump(called, tmp_path / "plain")
    got = {r["locator"]: import_rules.call_kind(r) for r in plain.full["calls"]}
    assert got == {f"Call[{i}]": k[0] if k else None for i, (_a, _f, k) in enumerate(CALLS, 1)}
    d = ufdr_check.run(called).shareable
    (c,) = [c for c in d["checks"] if c["record"] == "calls" and c["check"] == "kind"]
    assert (c["compared"], c["differ"]) == (len(CALLS), 0)


@pytest.mark.parametrize(
    ("sql", "record", "check"),
    [
        ("UPDATE message_services SET service = 'mms' WHERE service = 'sms'", "messages",
         "service"),
        ("DELETE FROM message_services WHERE service = 'imessage'", "messages", "service"),
        ("INSERT INTO message_services SELECT id, 'sms', 'x' FROM messages WHERE id NOT IN"
         " (SELECT message_id FROM message_services) LIMIT 1", "messages", "service"),
        ("UPDATE call_kinds SET kind = 'voice' WHERE kind = 'video'", "calls", "kind"),
        ("DELETE FROM call_kinds WHERE kind = 'voicemail'", "calls", "kind"),
    ],
)  # fmt: skip
def test_ufdr_check_catches_a_wrong_missing_or_invented_value(
    typed, called, monkeypatch, sql, record, check
):
    real = UfdrImporter.import_source

    def broken(self, path, conn):
        src = real(self, path, conn)
        conn.execute(sql)
        return src

    monkeypatch.setattr(UfdrImporter, "import_source", broken)
    d = ufdr_check.run(typed if record == "messages" else called).shareable
    (c,) = [c for c in d["checks"] if c["record"] == record and c["check"] == check]
    assert c["differ"] >= 1 and d["differences"] >= 1


# ---------------------------------------------------------------- Cellebrite Excel


def _xlsx(tmp_path: Path, sheets: dict[str, list[list]]) -> Path:
    path = tmp_path / "r.xlsx"
    write_xlsx(path, list(sheets.items()))
    return path


def test_an_excel_reports_type_column_gives_the_service_not_the_sheet_title(tmp_path):
    head = ["#", "From", "To", "Timestamp", "Body", "Direction", "Message Type"]
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    rows = [
        [i, "+15550100002 Jo", "+15550100001", when, f"b{i}", d, kind]
        for i, (d, kind) in enumerate(
            [("Incoming", "SMS"), ("Incoming", "iMessage"), ("Incoming", None), (None, "MMS"),
             ("Outgoing", "Group"), ("Incoming", "SMS/MMS"), (None, "Incoming")], 1)
    ]  # fmt: skip
    path = _xlsx(tmp_path, {"SMS Messages": [head, *rows]})
    conn, payload = _import(path, CellebriteExcelImporter)
    assert _services(conn) == {
        "SMS Messages!2": ("sms", "SMS"),
        "SMS Messages!3": ("imessage", "iMessage"),
        "SMS Messages!5": ("mms", "MMS"),
    }
    # a Type that is no service is listed, a direction in it is not (Claude review on #364)
    assert _codes(conn)["service_not_read"] == ("SMS Messages!6", "SMS Messages!7")
    # 'MMS' was read as the service, so it is not listed as a direction Mabillon cannot read
    assert "MMS" not in payload.get("unmapped_direction_values", {})


def test_an_excel_call_log_gives_the_kind_its_columns_state(tmp_path):
    head = ["#", "Source", "Parties", "Direction", "Call Type", "Video Call", "Timestamp",
            "Duration"]  # fmt: skip
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    cases = [
        ("Incoming", "Voice", None, ("voice", "Voice")),
        ("Incoming", None, "Yes", ("video", "Yes")),
        ("Incoming", None, "No", ("voice", "No")),
        ("Incoming", None, None, None),
        ("Outgoing", "Video", "No", None),
    ]
    rows = [
        [i, "Signal", "+15550100002", d, t, v, when, "00:01:00"]
        for i, (d, t, v, _k) in enumerate(cases, 1)
    ]
    conn, _p = _import(_xlsx(tmp_path, {"Call Log": [head, *rows]}), CellebriteExcelImporter)
    assert _kinds(conn) == {f"Call Log!{i}": c[3] for i, c in enumerate(cases, 2) if c[3]}
    assert _codes(conn)["call_kind_columns_disagree"] == ("Call Log!6",)
    dirs = [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY locator")]
    assert dirs == ["incoming"] * 4 + ["outgoing"]


CALL_STATUSES = [  # Direction, Status -> direction stored
    ("Incoming", "Unknown", "incoming"),
    ("Outgoing", "Unknown", "outgoing"),
    ("Incoming", None, "incoming"),
    ("Incoming", "Missed", "missed"),
    ("Incoming", "Cancelled", "unknown"),
    (None, "Unknown", "unknown"),
]


def test_a_call_status_of_unknown_leaves_the_stated_direction_in_excel(tmp_path):
    head = ["#", "Source", "Parties", "Direction", "Status", "Timestamp", "Duration"]
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    rows = [
        [i, "Signal", "+15550100002", d, s, when, "00:00:00"]
        for i, (d, s, _w) in enumerate(CALL_STATUSES, 1)
    ]
    conn, _p = _import(_xlsx(tmp_path, {"Call Log": [head, *rows]}), CellebriteExcelImporter)
    got = [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY locator")]
    assert got == [w for _d, _s, w in CALL_STATUSES]


def test_a_second_type_column_is_read_for_the_service_and_the_kind(tmp_path):
    """'Type' beside 'Message Type' or 'Call Type': a disagreement is never stored as either
    (Claude review on #364)."""
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    texts = [["#", "From", "To", "Timestamp", "Body", "Type", "Message Type"]] + [
        [i, "+15550100002 Jo", "+15550100001", when, f"b{i}", a, b]
        for i, (a, b) in enumerate([("iMessage", "SMS"), ("Incoming", "MMS"), ("SMS", None)], 1)
    ]
    calls = [["#", "Source", "Parties", "Timestamp", "Duration", "Type", "Call Type"]] + [
        [i, "Signal", "+15550100002", when, "00:01:00", a, b]
        for i, (a, b) in enumerate([("Voice", "Video"), ("Incoming", "Video")], 1)
    ]
    path = _xlsx(tmp_path, {"SMS Messages": texts, "Call Log": calls})
    conn, _p = _import(path, CellebriteExcelImporter)
    assert _services(conn) == {"SMS Messages!3": ("mms", "MMS"), "SMS Messages!4": ("sms", "SMS")}
    assert _kinds(conn) == {"Call Log!3": ("video", "Video")}
    assert _codes(conn)["service_columns_disagree"] == ("SMS Messages!2",)
    assert _codes(conn)["call_kind_columns_disagree"] == ("Call Log!2",)
    said = {i.plain for i in coverage.summary(conn, "s").items if i.code == "duplicate_column"}
    assert len(said) == 2 and all("read only for the message's service" in x for x in said)


# ---------------------------------------------------------------- AXIOM

SMS_TS = "Message Sent Date/Time - UTC+00:00 (M/d/yyyy)"
CALL_TS = "Call Date/Time - UTC+00:00 (M/d/yyyy)"


def _axiom(tmp_path: Path, name: str, hits: list[list[tuple[str, str | None]]]):
    path = write_xml(tmp_path / "a.xml", axiom_report_xml([(name, hits)]))
    return _import(path, AxiomImporter)


def test_an_axiom_hits_own_field_gives_the_service_never_the_artifact_name(tmp_path):
    def hit(body: str, **extra: str) -> list[tuple[str, str | None]]:
        return [("Sender", JO[0]), ("Message", body), (SMS_TS, "3/5/2026 9:31:00 PM"),
                *extra.items()]  # fmt: skip

    conn, _p = _axiom(
        tmp_path,
        "iOS iMessage/SMS/MMS",
        [
            hit("a", Service="iMessage"),
            hit("b", Service="SMS"),
            hit("c"),
            hit("d", Type="MMS"),
            hit("e", Type="Incoming", Service="RCS"),
            hit("f", Type="SMS", Service="iMessage"),
            hit("g", Service="Unknown"),
        ],
    )
    assert _services(conn) == {
        "Artifact[1]/Hit[1]": ("imessage", "iMessage"),
        "Artifact[1]/Hit[2]": ("sms", "SMS"),
        "Artifact[1]/Hit[4]": ("mms", "MMS"),
        "Artifact[1]/Hit[5]": ("rcs", "RCS"),
    }
    assert _codes(conn)["service_columns_disagree"] == ("Artifact[1]/Hit[6]",)
    # filled, but no service Mabillon reads: listed (Claude review on #364)
    assert _codes(conn)["service_not_read"] == ("Artifact[1]/Hit[7]",)


def test_an_android_sms_artifact_states_no_service_by_its_name(tmp_path):
    conn, _p = _axiom(tmp_path, "Android SMS", [[("Sender", JO[0]), ("Message", "a")]])
    assert conn.execute("SELECT count(*) FROM messages").fetchone() == (1,)
    assert not _services(conn)


def test_an_axiom_calls_type_gives_its_kind_and_only_a_call_word_changes_its_direction(tmp_path):
    def hit(**extra: str) -> list[tuple[str, str | None]]:
        fields = {k.replace("_", " "): v for k, v in extra.items()}
        return [("Partner", JO[0]), (CALL_TS, "3/5/2026 9:31:00 PM"),
                *fields.items()]  # fmt: skip

    conn, _p = _axiom(
        tmp_path,
        "iOS Call Logs",
        [
            hit(Direction="Incoming", Call_Type="FaceTime Video"),
            hit(Direction="Outgoing", Call_Type="Phone"),
            hit(Direction="Incoming", Video_Call="No"),
            hit(Direction="Incoming", Call_Type="Voicemail"),
            hit(Direction="Unknown", Call_Type="Voicemail"),
            hit(Direction="Incoming", Video_Call="Maybe"),
        ],
    )
    assert _kinds(conn) == {
        "Artifact[1]/Hit[1]": ("video", "FaceTime Video"),
        "Artifact[1]/Hit[3]": ("voice", "No"),
        "Artifact[1]/Hit[5]": ("voicemail", "Voicemail"),
    }
    dirs = [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY locator")]
    # Incoming beside Voicemail was not put through, as in a UFDR or Excel call; a kind or a label
    # ("Phone") leaves the direction as it is
    assert dirs == ["incoming", "outgoing", "incoming", "unknown", "unknown", "incoming"]
    assert _codes(conn)["call_kind_not_read"] == ("Artifact[1]/Hit[6]",)


# a further column beside Direction Incoming -> direction stored: no column hides another
FURTHER = [
    ("Outgoing", "unknown"),
    ("Dialed", "unknown"),
    ("Missed", "missed"),
    ("Rejected", "missed"),
    ("Blocked", "unknown"),
    ("Voicemail", "unknown"),
    ("Incoming", "incoming"),
    ("Phone", "incoming"),
    ("Cellular call", "incoming"),
    ("Voice", "incoming"),
    (None, "incoming"),
    # words not read, as in a first Type or a Status (duet review of #394)
    ("Cancelled", "unknown"),
    ("Busy", "unknown"),
    ("Failed", "unknown"),
    ("Hung up", "unknown"),
    ("Unknown", "unknown"),
]


@pytest.mark.parametrize("status", ["Unknown", None])
@pytest.mark.parametrize("types", [("Type", "Call Type"), ("Call Type", "Type")])
@pytest.mark.parametrize("kind", ["Voice", "Phone"])
def test_no_excel_column_hides_another_ones_direction(tmp_path, status, types, kind):
    """The word in the second Type column, then in the first: the order says nothing."""
    head = ["#", "Source", "Parties", "Direction", *types, "Status", "Timestamp"]
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    cells = {"Type": kind}
    rows = [
        [i, "Signal", "+15550100002", "Incoming",
         *(cells.get(t, further) for t in types), status, when]
        for i, (further, _w) in enumerate(FURTHER, 1)
    ]  # fmt: skip
    conn, payload = _import(_xlsx(tmp_path, {"Call Log": [head, *rows]}), CellebriteExcelImporter)
    got = [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY rowid")]
    assert got == [w for _f, w in FURTHER]
    unread = {"Cancelled", "Busy", "Failed", "Hung up", "Unknown"}
    assert unread <= set(payload["unmapped_direction_values"])


@pytest.mark.parametrize("status", ["Unknown", None])
@pytest.mark.parametrize("first", [True, False])
def test_no_axiom_field_hides_another_ones_direction(tmp_path, status, first):
    """Call Type before or after Direction in the hit: the order says nothing."""
    hits = []
    for further, _w in FURTHER:
        said = [("Direction", "Incoming"), *([("Call Type", further)] if further else [])]
        hits.append(
            [("Partner", JO[0]), ("Call Date/Time", "3/5/2026 9:31:00 PM"),
             *(reversed(said) if first else said), *([("Call Status", status)] if status else [])]
        )  # fmt: skip
    conn, _p = _axiom(tmp_path, "iOS Call Logs", hits)
    got = [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY rowid")]
    assert got == [w for _f, w in FURTHER]


@pytest.mark.parametrize("column", ["Call Status", "Status"])
def test_a_call_status_of_unknown_leaves_the_stated_direction_in_axiom(tmp_path, column):
    hits = [
        [("Partner", JO[0]), ("Call Date/Time", "3/5/2026 9:31:00 PM"),
         *([("Direction", d)] if d else []), *([(column, s)] if s else [])]
        for d, s, _w in CALL_STATUSES
    ]  # fmt: skip
    conn, _p = _axiom(tmp_path, "iOS Call Logs", hits)
    got = [d for (d,) in conn.execute("SELECT direction FROM calls ORDER BY locator")]
    assert got == [w for _d, _s, w in CALL_STATUSES]


def test_every_axiom_field_that_may_state_a_service_or_kind_is_read(tmp_path):
    """Service beside Message Service, and Call Type beside Type: neither hides the other
    (Claude review on #364)."""

    def hit(**extra: str) -> list[tuple[str, str | None]]:
        fields = {k.replace("_", " "): v for k, v in extra.items()}
        return [("Sender", JO[0]), ("Message", "a"), *fields.items()]

    conn, _p = _axiom(
        tmp_path,
        "Android SMS",
        [
            hit(Service="SMS", Message_Service="iMessage"),
            hit(Message_Service="RCS"),
            hit(Type="Incoming", Message_Type="MMS"),
            hit(Type="Text", Service="SMS"),
            hit(Type="Text"),
            # another service named in words not read whole (Claude review on #364)
            hit(Service="iMessage", Type="SMS/MMS"),
            hit(Message_Service="RCS Chat", Service="iMessage"),
            hit(Type="Incoming SMS"),
            hit(Type="Incoming SMS", Service="SMS"),
        ],
    )
    assert _services(conn) == {
        "Artifact[1]/Hit[2]": ("rcs", "RCS"),
        "Artifact[1]/Hit[3]": ("mms", "MMS"),
        "Artifact[1]/Hit[4]": ("sms", "SMS"),
        "Artifact[1]/Hit[9]": ("sms", "SMS"),
    }
    assert _codes(conn)["service_columns_disagree"] == tuple(
        f"Artifact[1]/Hit[{n}]" for n in (1, 6, 7)
    )
    assert _codes(conn)["service_not_read"] == ("Artifact[1]/Hit[5]", "Artifact[1]/Hit[8]")

    def call(**extra: str) -> list[tuple[str, str | None]]:
        fields = {k.replace("_", " "): v for k, v in extra.items()}
        return [("Partner", JO[0]), (CALL_TS, "3/5/2026 9:31:00 PM"), *fields.items()]

    conn, _p = _axiom(
        tmp_path,
        "iOS Call Logs",
        [
            call(Direction="Incoming", Call_Type="Incoming", Type="FaceTime Video"),
            call(Direction="Incoming", Call_Type="Voice", Type="Video"),
        ],
    )
    assert _kinds(conn) == {"Artifact[1]/Hit[1]": ("video", "FaceTime Video")}
    assert _codes(conn)["call_kind_columns_disagree"] == ("Artifact[1]/Hit[2]",)


def test_a_hit_holding_only_a_service_or_a_kind_is_not_a_record(tmp_path):
    conn, _p = _axiom(tmp_path, "Android SMS", [[("Message", "a")], [("Service", "SMS")]])
    assert conn.execute("SELECT count(*) FROM messages").fetchone() == (1,)


# ---------------------------------------------------------------- repeated and odd columns
# (fourth Claude review on #364)


def _both_checks_agree(path: Path, tmp_path: Path) -> None:
    assert ufdr_check.run(path).shareable["differences"] == 0
    conn, _p = _import(path)
    plain = import_check.plain_dump(path, tmp_path / "plain")
    for r in plain.full["messages"]:
        want = import_rules.service(r)
        assert _services(conn).get(r["locator"], (None,))[0] == want, r["locator"]
    for r in plain.full["calls"]:
        want = import_rules.call_kind(r)
        assert _kinds(conn).get(r["locator"], (None,))[0] == want, r["locator"]


def test_a_ufdr_field_written_twice_with_two_values_is_listed(tmp_path):
    chat = _chat(_msg("m1", "Sms", field("Type", "IMessage")), _msg("m2", "Sms"))
    call = _call("c1", "Signal", VideoCall="False")
    cut = call.rindex("</model>")
    call = call[:cut] + field("VideoCall", "True") + call[cut:]
    path = _ufdr(tmp_path / "twice.ufdr", Chat=[chat], Call=[call])
    conn, _p = _import(path)
    assert _services(conn) == {"Chat[1]/Messages[2]": ("sms", "Sms")} and not _kinds(conn)
    assert _codes(conn)["service_columns_disagree"] == ("Chat[1]/Messages[1]",)
    assert _codes(conn)["call_kind_columns_disagree"] == ("Call[1]",)
    said = [i.plain for i in coverage.summary(conn, "s").items if i.code == "duplicate_column"]
    assert len(said) == 2 and all("read only for the message's service" in x for x in said)
    _both_checks_agree(path, tmp_path)


def test_a_ufdr_message_type_field_is_read_beside_type(tmp_path):
    chat = _chat(
        _msg("m1", "Sms", field("MessageType", "iMessage")),
        _msg("m2", None, field("MessageType", "iMessage")),
        _msg("m3", "Mms", field("MessageType", "RCS Chat")),
    )
    path = _ufdr(tmp_path / "mt.ufdr", Chat=[chat])
    conn, _p = _import(path)
    assert _services(conn) == {"Chat[1]/Messages[2]": ("imessage", "iMessage")}
    assert len(_codes(conn)["service_columns_disagree"]) == 2
    _both_checks_agree(path, tmp_path)


@pytest.mark.parametrize("types", [(None, "RCS Chat"), ("SMS/MMS", None), ("Text", "SMS/MMS")])
def test_a_copy_that_alone_says_something_unread_is_kept_and_listed(tmp_path, types):
    guid = field("Identifier", "0E9A6B1C-1111-2222-3333-444455556666")
    chat = _chat(*(_msg(f"m{i}", t, guid) for i, t in enumerate(types)))
    path = _ufdr(tmp_path / "unread.ufdr", Chat=[chat])
    conn, payload = _import(path)
    assert not payload["ufdr"]["held_twice"] and not _services(conn)
    assert len(_codes(conn)["service_not_read"]) == len([t for t in types if t])
    assert payload["counts"]["messages_that_may_be_held_twice"] == 1
    assert ufdr_check.run(path).shareable["differences"] == 0


def test_every_type_and_video_column_of_a_report_is_read(tmp_path):
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    texts = [
        ["#", "Source", "From", "To", "Timestamp", "Body", "Type", "Type", "Message Type"],
        [1, "Native Messages", "+15550100002", "+15550100001", when, "a", "SMS", "SMS", "iMessage"],
        [2, "Native Messages", "+15550100002", "+15550100001", when, "b", "SMS", "SMS", "SMS"],
        # a service in other words is listed on any app
        [3, "Google Messages", "+15550100002", "+15550100001", when, "c", "RCS Chat", None, None],
        [4, "com.apple.MobileSMS", "+15550100002", "+15550100001", when, "d", None, "SMS/MMS",
         None],
        [5, "WhatsApp", "+15550100002", "+15550100001", when, "e", "Text", None, None],
    ]  # fmt: skip
    calls = [
        ["#", "Source", "Parties", "Timestamp", "Duration", "Video Call", "Video Call"],
        [1, "Signal", "+15550100002", when, "00:01:00", "No", "Yes"],
        [None, None, None, None, None, "No", None],  # no call: a value in a kind column alone
    ]
    path = _xlsx(tmp_path, {"SMS Messages": texts, "Call Log": calls})
    conn, _p = _import(path, CellebriteExcelImporter)
    assert _services(conn) == {"SMS Messages!3": ("sms", "SMS")}
    codes = _codes(conn)
    assert codes["service_columns_disagree"] == ("SMS Messages!2",)
    assert codes["service_not_read"] == ("SMS Messages!4", "SMS Messages!5")
    assert conn.execute("SELECT count(*) FROM calls").fetchone() == (1,) and not _kinds(conn)
    assert codes["call_kind_columns_disagree"] == ("Call Log!2",)
    assert "rows_skipped_no_values_in_known_columns" in codes


def test_an_axiom_field_written_twice_with_two_values_is_listed(tmp_path):
    conn, _p = _axiom(tmp_path, "Android SMS", [
        [("Sender", JO[0]), ("Message", "a"), ("Type", "SMS"), ("Type", "iMessage")]
    ])  # fmt: skip
    assert not _services(conn)
    assert _codes(conn)["service_columns_disagree"] == ("Artifact[1]/Hit[1]",)
    (said,) = [i.plain for i in coverage.summary(conn, "s").items if i.code == "duplicate_column"]
    assert "read only for the message's service" in said


# ---------------------------------------------------------------- every column and field counts
# (fifth Claude review on #364)


def test_a_reports_service_column_is_read_for_the_service_beside_type(tmp_path):
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    ends = ["+15550100002 Jo", "+15550100001", when]
    texts = [["#", "Service", "From", "To", "Timestamp", "Body", "Type", "Message Service"]] + [
        [i, s, *ends, f"b{i}", t, m]
        for i, (s, t, m) in enumerate(
            [("iMessage", "SMS", None), ("iMessage", "Incoming", None), ("SMS", "SMS", "RCS"),
             ("Native Messages", "SMS", None), ("Native Messages", None, None)], 1)
    ]  # fmt: skip
    conn, _p = _import(_xlsx(tmp_path, {"SMS Messages": texts}), CellebriteExcelImporter)
    assert _services(conn) == {
        "SMS Messages!3": ("imessage", "iMessage"),
        "SMS Messages!5": ("sms", "SMS"),
    }
    codes = _codes(conn)
    assert codes["service_columns_disagree"] == ("SMS Messages!2", "SMS Messages!4")
    assert "service_not_read" not in codes  # the app's own name is no service left unread
    apps = {a for (a,) in conn.execute("SELECT app FROM threads")}
    assert apps == {"iMessage", "SMS", "Native Messages"}  # still read as the app too


def test_a_second_direction_or_status_column_is_read_for_the_kind(tmp_path):
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    calls = [
        ["#", "Source", "Parties", "Timestamp", "Direction", "Call Direction", "Video Call"],
        [1, "Signal", "+15550100002", when, "Incoming", "Incoming Video", "No"],
        [2, "Signal", "+15550100002", when, "Incoming", "Incoming", "No"],
    ]
    conn, _p = _import(_xlsx(tmp_path, {"Call Log": calls}), CellebriteExcelImporter)
    assert _kinds(conn) == {"Call Log!3": ("voice", "No")}
    assert _codes(conn)["call_kind_columns_disagree"] == ("Call Log!2",)

    def hit(*extra: tuple[str, str]) -> list[tuple[str, str | None]]:
        return [("Partner", JO[0]), (CALL_TS, "3/5/2026 9:31:00 PM"), *extra]

    conn, _p = _axiom(
        tmp_path,
        "iOS Call Logs",
        [
            hit(("Call Status", "Answered"), ("Status", "Missed Video Call"), ("Video Call", "No")),
            hit(("Direction", "Incoming"), ("Call Direction", "Video"), ("Video Call", "No")),
            hit(("Direction", "Incoming"), ("Call Status", "Answered"), ("Video Call", "No")),
        ],
    )
    assert _kinds(conn) == {"Artifact[1]/Hit[3]": ("voice", "No")}
    assert _codes(conn)["call_kind_columns_disagree"] == (
        "Artifact[1]/Hit[1]",
        "Artifact[1]/Hit[2]",
    )


def test_one_hits_repeated_field_says_nothing_about_the_others(tmp_path):
    def hit(*types: str | None) -> list[tuple[str, str | None]]:
        return [("Sender", JO[0]), ("Message", "a"), *(("Type", t) for t in types)]

    conn, _p = _axiom(
        tmp_path,
        "Android SMS",
        [hit("SMS", "iMessage"), hit("SMS"), hit(None, "MMS"), hit("Incoming", "Incoming"),
         hit("RCS", "RCS")],
    )  # fmt: skip
    assert _services(conn) == {
        "Artifact[1]/Hit[2]": ("sms", "SMS"),
        "Artifact[1]/Hit[3]": ("mms", "MMS"),
        "Artifact[1]/Hit[5]": ("rcs", "RCS"),
    }
    codes = _codes(conn)
    assert codes["service_columns_disagree"] == ("Artifact[1]/Hit[1]",)
    assert "service_not_read" not in codes  # a direction written twice names no service


def test_a_hit_holding_only_a_message_type_beside_a_type_field_is_not_a_record(tmp_path):
    hits = [[("Message", "a"), ("Type", "SMS")], [("Message Type", "SMS")]]
    conn, _p = _axiom(tmp_path, "Android SMS", hits)
    assert conn.execute("SELECT count(*) FROM messages").fetchone() == (1,)


def test_a_repeated_ufdr_field_counts_with_both_its_values(tmp_path):
    def call(cid: str, *more: str, **fields: str) -> str:
        c = _call(cid, "Signal", **fields)
        cut = c.rindex("</model>")
        return c[:cut] + "".join(more) + c[cut:]

    chat = _chat(
        _msg("m1", "", field("Type", "Sms"), body="a"),  # a blank first one hides nothing
        _msg("m2", "Sms", field("Type", "Sms"), body="b"),
        _msg("m3", "", field("Type", "SMS/MMS"), body="c"),
    )
    other = _chat(
        _msg("w1", "AppMessage", field("Type", "AppMessage"), app="WhatsApp"),
        app="WhatsApp",
        key="k2",
    )
    calls = [
        call("c1", field("Status", "Answered"), Status="Answered", Direction="Incoming"),
        call("c2", field("VideoCall", "True"), VideoCall=""),
        call("c3", field("Direction", "Incoming"), Direction="Incoming", VideoCall="False"),
    ]
    path = _ufdr(tmp_path / "both.ufdr", Chat=[chat, other], Call=calls)
    conn, _p = _import(path)
    assert _services(conn) == {
        "Chat[1]/Messages[1]": ("sms", "Sms"),
        "Chat[1]/Messages[2]": ("sms", "Sms"),
    }
    assert _kinds(conn) == {"Call[2]": ("video", "True"), "Call[3]": ("voice", "False")}
    codes = _codes(conn)
    assert codes["service_not_read"] == ("Chat[1]/Messages[3]",)
    assert not {"service_columns_disagree", "call_kind_columns_disagree"} & codes.keys()
    _both_checks_agree(path, tmp_path)


def test_an_axiom_chat_artifacts_type_is_not_read_and_is_said_not_to_be(tmp_path):
    """Sixth Claude review on #364: read for an SMS artifact only, as coverage says."""
    conn, payload = _axiom(tmp_path, "Android Google Messages", [
        [("Sender", JO[0]), ("Message", "a"), ("Type", "RCS"), ("Service", "SMS")]
    ])  # fmt: skip
    (table,) = [t for t in payload["tables"] if t["name"] == "Android Google Messages"]
    assert table["kind"] == "chats" and table["unknown_columns"] == ["Type", "Service"]
    assert not _services(conn) and "service_columns_disagree" not in _codes(conn)


def test_an_axiom_sms_artifact_grouped_by_a_chat_id_is_read_as_one_without(tmp_path):
    """Seventh Claude review on #364."""

    def hit(*extra: tuple[str, str]) -> list[tuple[str, str | None]]:
        return [("Sender", JO[0]), ("Message", "a"), *extra]

    cases = [
        (hit(("Service", "iMessage")), ("imessage", "iMessage")),
        (hit(("Service", "iMessage"), ("Type", "SMS")), None),
        (hit(("Service", "SMS/MMS")), None),
        (hit(("Type", "SMS"), ("Type", "iMessage")), None),
    ]
    for chat_id in ([], [("Chat ID", "7")]):
        hits = [[*h, *chat_id] for h, _want in cases]
        conn, payload = _axiom(tmp_path, "iOS iMessage/SMS/MMS", hits)
        assert _services(conn) == {"Artifact[1]/Hit[1]": cases[0][1]}
        assert _codes(conn)["service_columns_disagree"] == (
            "Artifact[1]/Hit[2]",
            "Artifact[1]/Hit[4]",
        )
        assert _codes(conn)["service_not_read"] == ("Artifact[1]/Hit[3]",)
        assert payload["tables"][0]["kind"] == ("chats" if chat_id else "sms")


def test_an_apps_own_name_in_a_service_column_is_no_service(tmp_path):
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    rows = [("GO SMS Pro", None), ("GO SMS Pro", "Incoming"), ("GO SMS Pro", "MMS"),
            ("SMS/MMS", None), ("SMS/MMS", "SMS")]  # fmt: skip
    texts = [["#", "Service", "From", "To", "Timestamp", "Body", "Type"]] + [
        [i, s, "+15550100002 Jo", "+15550100001", when, f"b{i}", t]
        for i, (s, t) in enumerate(rows, 1)
    ]
    conn, _p = _import(_xlsx(tmp_path, {"SMS Messages": texts}), CellebriteExcelImporter)
    assert _services(conn) == {"SMS Messages!4": ("mms", "MMS")}
    assert _codes(conn)["service_not_read"] == ("SMS Messages!5",)
    assert _codes(conn)["service_columns_disagree"] == ("SMS Messages!6",)


def test_a_stated_voice_call_beside_voicemail_and_a_direction_is_listed(tmp_path):
    calls = [
        _call("c1", "Signal", Direction="Incoming", Status="Voicemail", VideoCall="False"),
        _call("c2", None, Direction="Incoming", Status="Voicemail"),
    ]
    path = _ufdr(tmp_path / "vm.ufdr", Call=calls)
    conn, _p = _import(path)
    assert not _kinds(conn)
    assert _codes(conn)["call_kind_columns_disagree"] == ("Call[1]",)
    _both_checks_agree(path, tmp_path)


def test_words_running_into_message_do_not_name_imessage(tmp_path):
    kinds = [("Sms", "Multi Message"), ("Sms", "Emoji Message"), ("Sms", "wi_fi-message"),
             ("Sms", "Incoming i-Message"), ("Sms", "iMessage/SMS"), ("I Message", None),
             ("RcsChat", "Sms")]  # fmt: skip
    msgs = [
        _msg(f"m{i}", a, field("MessageType", b), body=str(i)) for i, (a, b) in enumerate(kinds)
    ]
    wechat = _chat(_msg("w", "Emoji Message", app="WeChat"), app="WeChat", key="k2")
    path = _ufdr(tmp_path / "im.ufdr", Chat=[_chat(*msgs), wechat])
    conn, _p = _import(path)
    at = [f"Chat[1]/Messages[{n}]" for n in range(1, 8)]
    assert _services(conn) == {
        **{at[n]: ("sms", "Sms") for n in range(3)},
        at[5]: ("imessage", "I Message"),
    }
    assert _codes(conn)["service_columns_disagree"] == (at[3], at[4], at[6])
    assert "service_not_read" not in _codes(conn)
    _both_checks_agree(path, tmp_path)


def test_a_copy_saying_one_service_in_two_fields_is_still_a_copy(tmp_path):
    """Eighth Claude review on #364."""
    guid = field("Identifier", "0E9A6B1C-1111-2222-3333-444455556666")
    chat = _chat(_msg("m1", "Sms", guid), _msg("m2", "Sms", field("MessageType", "SMS"), guid))
    path = _ufdr(tmp_path / "said.ufdr", Chat=[chat])
    conn, payload = _import(path)
    assert payload["ufdr"]["held_twice"]
    assert _services(conn) == {"Chat[1]/Messages[1]": ("sms", "Sms")}
    assert ufdr_check.run(path).shareable["differences"] == 0
    plain = import_check.plain_dump(path, tmp_path / "plain")
    assert len({frozenset(import_rules.service_said(r)) for r in plain.full["messages"]}) == 1


def test_an_apps_package_id_names_no_service(tmp_path):
    """Ninth Claude review on #364."""
    when = "3/15/2026 9:31:00 PM(UTC-5)"
    rows = [("com.android.mms", "SMS"), ("com.apple.MobileSMS", None), ("com.android.mms", "MMS")]
    texts = [["#", "Source", "Service", "From", "To", "Timestamp", "Body", "Type"]] + [
        [i, NATIVE, s, "+15550100002 Jo", "+15550100001", when, f"b{i}", t]
        for i, (s, t) in enumerate(rows, 1)
    ]
    conn, _p = _import(_xlsx(tmp_path, {"SMS Messages": texts}), CellebriteExcelImporter)
    assert _services(conn) == {"SMS Messages!2": ("sms", "SMS"), "SMS Messages!4": ("mms", "MMS")}
    assert not {"service_columns_disagree", "service_not_read"} & _codes(conn).keys()
    chat = _chat(_msg("m1", "Sms", field("MessageType", "com.android.mms")))
    path = _ufdr(tmp_path / "pkg.ufdr", Chat=[chat])
    assert _services(_import(path)[0]) == {"Chat[1]/Messages[1]": ("sms", "Sms")}
    _both_checks_agree(path, tmp_path)


# ---------------------------------------------------------------- what the import records


def test_the_import_digest_covers_the_side_rows(called):
    conn, _p = _import(called)
    (logged,) = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'import.rows'"
    ).fetchone()
    assert "call_kinds" in json.dumps(json.loads(logged))


def test_the_import_check_compares_service_and_kind(typed, tmp_path, monkeypatch):
    assert "service" in import_check.FIELDS["message"] and "kind" in import_check.FIELDS["call"]

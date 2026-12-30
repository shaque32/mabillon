"""LEAPP rows that must not read as more than they say (docs/ingest/leapp.md): messages not shown
as sent, notices an app wrote, one group call on several rows, an MMS that names one receiver of
several, a module that stopped, and two messages under one id. Expected values are restated from
that page, not from the importer."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from core.db import apply_schema
from core.ingest.leapp import LeappImporter
from eval.synthetic.leapp import DATA_VIEWS, HEADERS, NAMES, Lava

OWNER = "+19195550100"
ALICE = "+19195550111"
BOB = "+19195550122"
T = "2024-02-01T15:06:00Z"
NOT_SENT = "messages_not_shown_as_sent"
LATER = {"Message Timestamp": "2024-02-01T18:00:00Z"}
MORE = "messages_that_may_have_more_receivers"


def imported(tmp_path: Path, lv: Lava) -> dict[str, Any]:
    """The records an import stores and its coverage record."""
    conn = sqlite3.connect(":memory:")
    apply_schema(conn)
    LeappImporter(source_id="p").import_source(lv.write_zip(tmp_path / "out.zip"), conn)
    who = dict(conn.execute("SELECT id, identifier FROM accounts"))
    to: dict[str, list[str]] = {}
    for mid, account in conn.execute("SELECT message_id, account_id FROM message_recipients"):
        to.setdefault(mid, []).append(who[account])
    messages = {
        mid: (d, who.get(sender), sorted(to.get(mid, [])), body)
        for mid, d, sender, body in conn.execute(
            "SELECT id, direction, sender_account_id, body FROM messages"
        )
    }
    calls = [
        (d, who.get(a), who.get(b), n)
        for d, a, b, n in conn.execute(
            "SELECT direction, from_account_id, to_account_id, duration_s FROM calls"
        )
    ]
    ((found,),) = conn.execute("SELECT payload_json FROM source_coverage").fetchall()
    return {
        "messages": messages,
        "calls": calls,
        "cov": json.loads(found),
        "who": who,
        "names": dict(conn.execute("SELECT identifier, display_name FROM accounts")),
        "ids": [*messages],
    }


def flags(got: dict[str, Any]) -> set[str]:
    return {f for t in got["cov"]["tables"] for f in t.get("flag_counts", {})}


# ---------------------------------------------------------------- not shown as sent


def _iphone(from_me: str, **more: Any) -> dict[str, Any]:
    return {"Message Timestamp": T, "From Me": from_me, "Message": "ok", "Chat ID": "3",
            "Chat Contact ID": ALICE, "Chat Participants": ALICE, "Message Row ID": "12",
            "Destination Caller ID": OWNER, **more}  # fmt: skip


@pytest.mark.parametrize("sent", ["Yes", "", None, "No"])
def test_an_iphone_message_is_sent_only_when_its_row_says_so(tmp_path: Path, sent) -> None:  # noqa: ANN001
    lv = Lava()
    lv.add("sms", **_iphone("1", **{"Message Sent": sent}))
    got = imported(tmp_path, lv)
    ((mid, row),) = got["messages"].items()
    if sent == "Yes":
        assert row == ("outgoing", OWNER, [ALICE], "ok")
        assert NOT_SENT not in got["cov"]
    else:
        assert row == ("unknown", None, [ALICE], "ok")
        assert got["cov"][NOT_SENT] == {got["ids"][0]: [["Message Sent", sent or ""]]}
        assert OWNER in got["who"].values()  # the phone's own account is still recorded


def test_a_received_iphone_message_needs_no_sent_mark(tmp_path: Path) -> None:
    lv = Lava()
    lv.add("sms", **_iphone("0", Sender=ALICE))
    got = imported(tmp_path, lv)
    assert list(got["messages"].values()) == [("incoming", ALICE, [OWNER], "ok")]


def _gm(direction: str, sender: str, text: str, **more: str) -> dict[str, str]:
    return {"Message Timestamp": T, "Direction": direction, "Message Sender": sender,
            "Other Participant/Conversation Name": ALICE, "Message": text,
            "Message Type": "text/plain", "Conversation ID": "9", **more}  # fmt: skip


def test_a_google_messages_row_with_no_copy_in_the_phones_messages_has_no_direction(
    tmp_path: Path,
) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("get_sms_mms", **{"Date": T, "Type": "Sent", "Address": ALICE, "Body": "sent text",
                             "MSG ID": "6", "Thread ID": "2"})  # fmt: skip
    lv.add("get_googleMessages", **_gm("Outgoing", OWNER, "sent text"))
    lv.add("get_googleMessages", **_gm("Outgoing", OWNER, "only here", **LATER))
    lv.add("get_googleMessages", **_gm("Incoming", ALICE, "got this"))
    got = imported(tmp_path, lv)
    by_text = {row[3]: (mid, row[:3]) for mid, row in got["messages"].items()}
    assert set(by_text) == {"sent text", "only here", "got this"}
    assert by_text["sent text"][1][0] == "outgoing"
    assert by_text["only here"][1] == ("unknown", None, [ALICE])
    assert by_text["got this"][1][:2] == ("incoming", ALICE)
    assert [v for v in got["cov"][NOT_SENT].values()] == [[]]  # the table has no such column


@pytest.mark.parametrize("said", ["Failed", "Draft", "Outbox", "Queued"])
def test_an_android_text_or_mms_not_sent_names_no_sender(tmp_path: Path, said: str) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("get_sms_mms", **{"Date": T, "Type": said, "Address": ALICE, "Body": "text",
                             "MSG ID": "6", "Thread ID": "2"})  # fmt: skip
    lv.add("get_sms_mms_mms", **{"Date": T, "Direction": said, "From Address": OWNER,
                                 "Body": "mms", "MSG ID": "40", "Thread ID": "2",
                                 "To Address": ALICE})  # fmt: skip
    got = imported(tmp_path, lv)
    by_text = {row[3]: row[:3] for row in got["messages"].values()}
    assert by_text["text"][:2] == ("unknown", None)
    assert by_text["mms"] == ("unknown", None, [ALICE])
    assert sorted(got["cov"][NOT_SENT].values()) == [[["Direction", said]], [["Type", said]]]


def _snap(state: str | None, direction: str = "Outgoing", sender: str = "me", **more: Any) -> dict:
    return {"Creation Timestamp": T, "Message Direction": direction, "Sender Username": sender,
            "Message Text": "hi", "Record Origin": "Live", "Sender ID": f"id-{sender}",
            "Message State Type": state, "Conversation ID": "c1",
            "Client Message ID": "1", **more}  # fmt: skip


@pytest.mark.parametrize(
    ("state", "direction", "want"),
    [
        ("COMMITTED", "Outgoing", "outgoing"),
        ("SENDING", "Outgoing", "unknown"),
        ("FAILED", "Outgoing", "unknown"),
        ("PREPARING", "Outgoing", "unknown"),
        (None, "Outgoing", "unknown"),
        ("SENDING", "Incoming", "incoming"),  # what another phone sent did arrive
    ],
)
def test_a_snapchat_message_still_being_sent_is_not_sent(
    tmp_path: Path, state: str | None, direction: str, want: str
) -> None:
    lv = Lava()
    lv.add("snapchatMessages", **_snap(state, direction))
    got = imported(tmp_path, lv)
    ((got_direction, sender, _, _),) = got["messages"].values()
    assert got_direction == want
    assert (sender is None) == (want == "unknown")
    held = [[["Message State Type", state or ""]]] if want == "unknown" else []
    assert list(got["cov"].get(NOT_SENT, {}).values()) == held


def test_a_snapchat_table_with_no_state_column_shows_nothing_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the phone received is still read; nothing is refused."""
    heads = tuple(h for h in HEADERS["snapchatMessages"] if h != "Message State Type")
    monkeypatch.setitem(HEADERS, "snapchatMessages", heads)
    lv = Lava()
    lv.add("snapchatMessages", **_snap(None))
    lv.add("snapchatMessages", **_snap(None, "Incoming", "bo", **{"Client Message ID": "2"}))
    got = imported(tmp_path, lv)
    assert [(d, s) for d, s, _, _ in got["messages"].values()] == [
        ("unknown", None), ("incoming", "bo"),
    ]  # fmt: skip
    assert [*got["cov"][NOT_SENT].values()] == [[]] and "sent_not_stated" in flags(got)


# ---------------------------------------------------------------- names kept


@pytest.mark.parametrize(
    ("written", "kept"),
    [
        ("dv_ruiz", "dv_ruiz"),
        ("D Ruiz (Local User)", "D Ruiz"),
        ("Local User", None),
        ("", None),
        ("Instagram User", None),
    ],  # the app's word for an account it no longer names
)
def test_a_chat_senders_username_is_kept_beside_its_id(
    tmp_path: Path, written: str, kept: str | None
) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("instagramDirectMessages", **{"Timestamp": T, "Direction": "Incoming",
           "Sender Username": written, "Sender ID": "178", "Message": "hi", "Thread": "t",
           "Thread ID": "t"})  # fmt: skip
    got = imported(tmp_path, lv)
    assert got["names"] == {"178": kept}


# ---------------------------------------------------------------- a notice an app wrote

_ONE = "get_whatsapp_one_to_one_messages"


@pytest.fixture
def whatsapp(monkeypatch: pytest.MonkeyPatch) -> None:
    """ALEAPP's WhatsApp table (whatsapp.py at ed1b63d), as its manifest describes it."""
    monkeypatch.setitem(
        HEADERS,
        _ONE,
        (("Message Timestamp", "datetime"), "Message Direction", "Sending Party JID",
         "Other Participant WA User Name", "Message", "Message Type", "Other Participant JID"),
    )  # fmt: skip
    monkeypatch.setitem(NAMES, _ONE, ("WhatsApp", "WhatsApp - One To One Messages"))
    monkeypatch.setitem(
        DATA_VIEWS,
        _ONE,
        {"conversationDiscriminatorColumn": "other_participant_jid", "textColumn": "message",
         "directionColumn": "message_direction", "directionSentValue": "Outgoing",
         "timeColumn": "message_timestamp", "senderColumn": "other_participant_wa_user_name",
         "sentMessageStaticLabel": "Local User"},
    )  # fmt: skip


@pytest.mark.parametrize("kind", ["Text", "System Message"])
def test_a_whatsapp_system_row_is_no_persons_message(
    tmp_path: Path, whatsapp: None, kind: str
) -> None:
    jid = "19195550111@s.whatsapp.net"
    lv = Lava(leapp="ALEAPP")
    lv.add(_ONE, **{"Message Timestamp": T, "Message Direction": "Incoming",
                    "Sending Party JID": jid, "Other Participant JID": jid,
                    "Message": "a line", "Message Type": kind})  # fmt: skip
    got = imported(tmp_path, lv)
    ((direction, sender, _, body),) = got["messages"].values()
    assert body == "a line"  # kept either way
    if kind == "Text":
        assert (direction, sender) == ("incoming", jid)
    else:
        assert (direction, sender) == ("unknown", None)
        assert "system_row" in flags(got)


# ---------------------------------------------------------------- one group call


def _wa_call(
    contact: str, call_id: str | None, direction: str = "Outgoing", length: str = "0:05:00"
) -> dict[str, Any]:
    return {"Starting Timestamp": T, "Duration H:M:S": length, "Direction": direction,
            "Contact ID": f"{contact[1:]}@s.whatsapp.net", "Missed": "No",
            "Call ID": call_id}  # fmt: skip


def test_rows_of_one_whatsapp_group_call_are_one_call_with_no_side(tmp_path: Path) -> None:
    lv = Lava()
    lv.add("whatsAppCallHistory", **_wa_call(ALICE, "c-1", "Incoming"))
    lv.add("whatsAppCallHistory", **_wa_call(BOB, "c-1", "Outgoing"))
    lv.add("whatsAppCallHistory", **_wa_call(BOB, "c-2", "Outgoing", "0:01:00"))
    got = imported(tmp_path, lv)
    assert len(got["calls"]) == 2
    assert ("unknown", None, None, 300) in got["calls"]
    (listed,) = got["cov"]["records_with_sides_written_twice"].values()
    assert len(listed) == 3  # both other parties, and whoever could not be read
    assert "rows_of_one_group_call" in flags(got)


def test_everyone_on_a_group_call_is_listed_by_a_code_never_a_number(tmp_path: Path) -> None:
    """The coverage record ships whole in every bundle (core/ingest/account_codes.py)."""
    lv = Lava()
    for who in (ALICE, BOB):
        lv.add("whatsAppCallHistory", **_wa_call(who, "c-1", "Outgoing"))
    cov = json.dumps(imported(tmp_path, lv)["cov"])
    assert ALICE[1:] not in cov and BOB[1:] not in cov


def test_one_call_written_twice_for_one_contact_keeps_its_sides(tmp_path: Path) -> None:
    """Two rows with one id and one other party are no group call; either may be a copy."""
    lv = Lava()
    for _ in range(2):
        lv.add("whatsAppCallHistory", **_wa_call(ALICE, "c-1", "Outgoing"))
    got = imported(tmp_path, lv)
    assert [d for d, *_ in got["calls"]] == ["outgoing"] * 2
    assert "rows_of_one_group_call" not in flags(got)
    assert "call_id_of_another_row" in flags(got)
    assert len(got["cov"]["numbered_copy_records"]) == 2


def test_whatsapp_calls_with_no_id_stay_apart(tmp_path: Path) -> None:
    lv = Lava()
    lv.add("whatsAppCallHistory", **_wa_call(ALICE, None))
    lv.add("whatsAppCallHistory", **_wa_call(BOB, None))
    assert len(imported(tmp_path, lv)["calls"]) == 2


# ---------------------------------------------------------------- a sent MMS to several people


@pytest.mark.parametrize("direction", ["Sent", "Received"])
def test_a_sent_mms_is_listed_as_maybe_having_more_receivers(
    tmp_path: Path, direction: str
) -> None:
    lv = Lava(leapp="ALEAPP")
    frm, to = (OWNER, ALICE) if direction == "Sent" else (ALICE, OWNER)
    lv.add("get_sms_mms_mms", **{"Date": T, "Direction": direction, "From Address": frm,
                                 "Body": "party", "MSG ID": "40", "Thread ID": "2",
                                 "To Address": to})  # fmt: skip
    got = imported(tmp_path, lv)
    assert got["cov"].get(MORE, []) == (got["ids"] if direction == "Sent" else [])


# ---------------------------------------------------------------- a module that stopped


def _module(name: str, artifact: str, status: str) -> dict[str, Any]:
    return {
        "module_name": name,
        "artifact_name": artifact,
        "module_status": status,
        "file_count": 1,
    }


@pytest.mark.parametrize(
    ("module", "status", "covered"),
    [
        (None, "", True),
        (_module("sms", "sms", "Complete"), "Complete", True),
        (_module("smsMedia", "sms", "Error"), "Error", False),
        (_module("wifi", "wifiNetworks", "Error"), "Error", True),
        (_module("wifi", "wifiNetworks", "No files found"), "", True),
    ],
)
def test_a_module_that_stopped_leaves_what_it_reads_not_held_in_full(
    tmp_path: Path, module: dict[str, Any] | None, status: str, covered: bool
) -> None:
    lv = Lava(modules=[module] if module else [])
    lv.add("sms", **_iphone("0", Sender=ALICE))
    got = imported(tmp_path, lv)
    assert ("Native Messages" in got["cov"]["apps_read_in_full"]) is covered
    named = [t for t in got["cov"]["not_imported"] if "ended with" in t.get("reason", "")]
    assert bool(named) == (status == "Error")


# ---------------------------------------------------------------- two messages under one id


def _sms(mid: str, body: str, who: str = ALICE, at: str = T) -> dict[str, str]:
    return {"Date": at, "Type": "Received", "Address": who, "Body": body, "MSG ID": mid,
            "Thread ID": "2"}  # fmt: skip


def test_a_spam_text_under_an_sms_id_is_kept_as_its_own_message(tmp_path: Path) -> None:
    """ALEAPP writes Samsung's spam_sms rows into the same table, with row ids of their own."""
    lv = Lava(leapp="ALEAPP")
    lv.add("get_sms_mms", **_sms("5", "hello"))
    lv.add("get_sms_mms", **_sms("5", "you won a prize", BOB))
    lv.add("get_sms_mms", **_sms("6", "bye"))
    lv.add("get_sms_mms", **{**_sms("7", "unsent"), "Type": "Draft"})  # beside a state it lists
    lv.add("get_sms_mms", **_sms("7", "one more"))
    got = imported(tmp_path, lv)
    assert sorted(row[3] for row in got["messages"].values()) == [
        "bye", "hello", "one more", "unsent", "you won a prize"
    ]  # fmt: skip
    assert "message_id_of_another_row" in flags(got)


PHONE = "data/data/com.android.providers.telephony/databases/mmssms.db"


@pytest.mark.parametrize(
    ("paths", "kept"),
    [
        ([PHONE, PHONE.replace("data/data", "data/user_de/0")], True),  # as on a public phone
        ([f"Dump/{PHONE}"], True),
        ([PHONE.replace("data/data", f"data/user_de/{u}") for u in (0, 10)], False),
        ([PHONE, f"backup/{PHONE}"], False),
    ],
)
def test_one_id_on_two_texts_is_two_stores_when_two_files_are_listed(
    tmp_path: Path, paths: list[str], kept: bool
) -> None:
    lv = Lava(leapp="ALEAPP", paths={"get_sms_mms": "\n".join(paths)})
    lv.add("get_sms_mms", **_sms("5", "hello"))
    lv.add("get_sms_mms", **_sms("5", "you won a prize", BOB))
    if kept:
        assert len(imported(tmp_path, lv)["messages"]) == 2
        return
    with pytest.raises(ValueError, match="more than one message"):
        imported(tmp_path, lv)


def test_the_same_text_twice_under_one_id_may_be_one_text(tmp_path: Path) -> None:
    lv = Lava(leapp="ALEAPP")
    lv.add("get_sms_mms", **_sms("5", "hello"))
    lv.add("get_sms_mms", **_sms("5", "hello"))
    got = imported(tmp_path, lv)
    assert len(got["messages"]) == 2
    assert got["cov"]["numbered_copy_records"] == sorted(got["ids"])


def test_a_google_messages_copy_names_the_sms_it_copies_when_two_share_an_id(
    tmp_path: Path,
) -> None:
    lv = Lava(leapp="ALEAPP")
    for body in ("one", "two"):
        lv.add("get_sms_mms", **{"Date": T, "Type": "Received", "Address": ALICE, "Body": body,
                                 "MSG ID": "5", "Thread ID": "1"})  # fmt: skip
    lv.add("get_googleMessages", **{"Message Timestamp": T, "Direction": "Incoming",
           "Message Sender": ALICE, "Other Participant/Conversation Name": ALICE,
           "Message": "one", "Message Type": "text/plain", "Conversation ID": "1"})  # fmt: skip
    got = imported(tmp_path, lv)
    text = json.dumps(got["cov"])
    assert "get_sms_mms/msg_id=5" not in text
    assert '"same_as": "get_sms_mms/rowid=1"' in text

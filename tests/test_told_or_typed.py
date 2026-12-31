"""Words a claim says one party told the other may have been said on a call of that day."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys

import pytest

from core import pipeline
from core.audit import plain_sentence, told_or_typed
from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import Proposal, TemplateAssumptionBuilder
from core.audit.checks import run_checks
from core.audit.rules import decide_verdict
from core.contracts import ClaimType, Verdict
from core.db import apply_schema, connect
from core.ingest.cellebrite_common import NO_SIDE_KEY, SEVERAL_ON_A_SIDE_KEY
from tests.checks.helpers import stipulate
from tests.fake_model import FakeModel
from tests.test_affidavit_wording import claim, proposal

QUOTE = "bring the van round"
DAY, LATER = "2026-06-02", "2026-06-09"
SIDES = (("reyes", "Marcus Reyes", "111"), ("diaz", "DIAZ", "222"), ("orlov", "ORLOV", "333"))


def case(
    typed: str, call: str | None, *, writer: str = "reyes", caller: str = "reyes"
) -> sqlite3.Connection:
    """A phone with one Signal message of the words, and maybe one call."""
    conn = connect(":memory:")
    apply_schema(conn)
    at = "2026-07-01T00:00:00Z"
    conn.execute(
        "INSERT INTO sources VALUES ('s','leapp','full_extraction','file_system','f','0',"
        "NULL,NULL,NULL,?)",
        (at,),
    )
    conn.execute("INSERT INTO devices VALUES ('d','s','x','Item 1',NULL,NULL,'UTC')")
    for key, name, number in SIDES:
        conn.execute(
            "INSERT INTO accounts VALUES (?,'s','x',?,'Signal',?,NULL)",
            (f"a:{key}", "d" if key == "diaz" else None, f"+1212555{number}0"),
        )
        conn.execute("INSERT INTO persons VALUES (?,?,'expert:t')", (f"person:{key}", name))
        conn.execute(
            "INSERT INTO identity_links VALUES (?,?,?,'confirmed','confirmed','t','expert:t',?)",
            (f"l:{key}", f"a:{key}", f"person:{key}", at),
        )
    conn.execute("INSERT INTO threads VALUES ('t','s','x','d','Signal',NULL)")
    conn.execute(
        "INSERT INTO messages (id,source_id,locator,thread_id,sender_account_id,direction,ts_utc,"
        "body) VALUES ('m1','s','x','t',?,'incoming',?,?)",
        (f"a:{writer}", f"{typed}T16:00:00Z", QUOTE),
    )
    conn.execute("INSERT INTO message_recipients VALUES ('m1','a:diaz',NULL)")
    if call is not None:
        conn.execute(
            "INSERT INTO calls (id,source_id,locator,device_id,app,from_account_id,to_account_id,"
            "direction,ts_utc,duration_s) VALUES ('c1','s','x','d','Signal',?,'a:diaz',"
            "'incoming',?,90)",
            (f"a:{caller}", f"{call}T18:00:00Z"),
        )
    return conn


def audit(
    conn: sqlite3.Connection,
    text: str,
    *,
    who: tuple[str, ...] = ("Marcus Reyes",),
    timed: bool = True,
    time_names: tuple[str, ...] = (),
    channels: list[str] | None = None,
    call_row: bool = False,
    words: str = "June 2, 2026",
    hours: tuple[str, str] = (f"{DAY}T00:00", "2026-06-03T00:00"),
) -> tuple[Verdict, str]:
    """The verdict of the claim, and why rows were refused. `timed` False: the model's time row
    names nobody."""
    window = {
        "as_written": words,
        "start": hours[0],
        "end": hours[1],
        "zone": "phone",
    }
    said = {"quoted_text": QUOTE, "people": list(who[:1]), "accounts": [], "phones": []}
    said["channels"] = channels if channels is not None else ["Signal"] if "Signal" in text else []
    items = [
        proposal("sender", **said).model_dump(),
        proposal(
            "record_time",
            window=window,
            **{**said, "people": list(time_names or who) if timed else []},
        ).model_dump(),
    ]
    if call_row:  # the time row is a call between them, with no words
        items[1] |= {"quoted_text": None, "channels": ["call"], "people": [*who, "DIAZ"]}
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": items})),
        conn,
        template="{claim} {paragraph} {templates} {channels}",
    )
    c = claim(text, ClaimType.COMMUNICATION)
    made = TemplateAssumptionBuilder(filler).build(c)
    checks = [r for a in made for r in run_checks(a, conn)]
    return (
        decide_verdict(c, made, [], checks, [], "run:t").verdict,
        " ".join(d.reason for d in filler.drops),
    )


TOLD = [
    f'On June 2, 2026, Marcus Reyes told DIAZ, "{QUOTE}".',
    f'On June 2, 2026, Marcus Reyes told DIAZ "{QUOTE}".',
    f'On June 2, 2026, Marcus Reyes asked DIAZ, "{QUOTE}".',
    f'Marcus Reyes told DIAZ "{QUOTE}" on June 2, 2026.',
]


@pytest.mark.parametrize("text", TOLD)
def test_words_typed_another_day_leave_a_claim_open_when_the_two_had_a_call_that_day(text: str):
    verdict, why = audit(case(LATER, DAY), text)
    assert verdict is Verdict.UNPROVEN
    assert "may have been said on a call" in why
    assert "c1" in why


@pytest.mark.parametrize("text", TOLD)
@pytest.mark.parametrize("call", [None, "2026-06-05"])
def test_without_a_call_that_day_the_other_day_still_contradicts(text: str, call: str | None):
    assert audit(case(LATER, call), text)[0] is Verdict.CONTRADICTED


@pytest.mark.parametrize("text", TOLD)
def test_a_call_with_somebody_else_that_day_changes_nothing(text: str):
    assert audit(case(LATER, DAY, caller="orlov"), text)[0] is Verdict.CONTRADICTED


@pytest.mark.parametrize("text", TOLD)
@pytest.mark.parametrize("call", [None, DAY])
def test_the_words_typed_that_day_still_support_it(text: str, call: str | None):
    assert audit(case(DAY, call), text)[0] is Verdict.SUPPORTED


@pytest.mark.parametrize("text", TOLD)
def test_somebody_elses_message_that_day_leaves_it_open_beside_a_call(text: str):
    assert audit(case(DAY, DAY, writer="orlov"), text)[0] is Verdict.UNPROVEN
    assert audit(case(DAY, None, writer="orlov"), text)[0] is Verdict.CONTRADICTED


@pytest.mark.parametrize(
    "text",
    [
        f'On June 2, 2026, Marcus Reyes told DIAZ on Signal, "{QUOTE}".',
        f'On June 2, 2026, Marcus Reyes wrote to DIAZ, "{QUOTE}".',
        f'On June 2, 2026, Marcus Reyes sent a message to DIAZ, "{QUOTE}".',
        f'On June 2, 2026, Marcus Reyes told DIAZ in a message, "{QUOTE}".',
    ],
)
def test_a_claim_of_a_message_is_contradicted_whatever_calls_there_were(text: str):
    assert audit(case(LATER, DAY), text)[0] is Verdict.CONTRADICTED


@pytest.mark.parametrize(
    ("text", "typed"),
    [
        ("REYES told DIAZ", False),
        ("REYES asked DIAZ at 9 p.m.", False),
        ("REYES said to DIAZ", False),
        ("REYES told DIAZ by text", True),
        ("REYES told DIAZ on WhatsApp", True),
        ("REYES told DIAZ in a group chat", True),
        ("REYES texted DIAZ", True),
        ("REYES e-mailed DIAZ", True),
        ("REYES sent DIAZ", True),
        ("REYES wrote DIAZ", True),
    ],
)
def test_the_words_for_a_typed_message(text: str, typed: bool):
    assert told_or_typed.names_a_message(text) is typed


T = TOLD[0]


@pytest.mark.parametrize("said", ["said", "asked", "told him"])
@pytest.mark.parametrize(
    ("call", "caller", "verdict"),
    [
        (DAY, "reyes", Verdict.UNPROVEN),
        (None, "reyes", Verdict.CONTRADICTED),
        (DAY, "orlov", Verdict.CONTRADICTED),
        (LATER, "reyes", Verdict.CONTRADICTED),
    ],
)
def test_a_claim_that_names_one_person_is_read_on_that_persons_calls(said, call, caller, verdict):
    text = f'On June 2, 2026, Marcus Reyes {said}, "{QUOTE}".'
    assert audit(case(LATER, call, caller=caller), text, timed=False)[0] is verdict


def other_call(sql: str) -> sqlite3.Connection:
    conn = case(LATER, DAY)
    conn.execute(f"UPDATE calls SET {sql}")
    return conn


@pytest.mark.parametrize(
    "sql",
    [
        "to_account_id = NULL",  # the phone's own side blank
        "ts_utc = NULL",
        "duration_s = NULL",
        "ts_utc = '2026-06-01T23:50:00Z', duration_s = NULL",  # how long it lasted is not known
        "ts_utc = '2026-06-01T23:50:00Z', duration_s = 1800",  # under way when the day began
    ],
)
def test_a_call_that_may_be_theirs_in_that_time_leaves_it_open(sql: str):
    assert audit(other_call(sql), T)[0] is Verdict.UNPROVEN


@pytest.mark.parametrize(
    "sql",
    [
        "ts_utc = '2026-06-01T23:50:00Z', duration_s = 60",
        "ts_utc = '2026-06-03T00:00:01Z'",
        "from_account_id = NULL, to_account_id = NULL",  # names nobody
        "from_account_id = 'a:orlov', to_account_id = NULL",
        "from_account_id = 'a:orlov', to_account_id = 'a:reyes'",
    ],
)
def test_a_call_that_is_not_theirs_in_that_time_changes_nothing(sql: str):
    assert audit(other_call(sql), T)[0] is Verdict.CONTRADICTED


def test_a_phone_call_between_the_same_numbers_is_theirs():
    conn = case(LATER, DAY)
    for key in ("reyes", "diaz"):
        conn.execute(
            "INSERT INTO accounts SELECT id || ':tel', source_id, locator, device_id, 'unknown',"
            " identifier, NULL FROM accounts WHERE id = ?",
            (f"a:{key}",),
        )
    conn.execute(
        "UPDATE calls SET app = 'unknown', from_account_id = 'a:reyes:tel',"
        " to_account_id = 'a:diaz:tel'"
    )
    assert audit(conn, T)[0] is Verdict.UNPROVEN


def test_a_blank_side_on_a_third_persons_phone_is_not_the_other_party():
    conn = other_call("to_account_id = NULL")
    conn.execute("UPDATE accounts SET device_id = NULL")
    conn.execute("UPDATE accounts SET device_id = 'd' WHERE id = 'a:orlov'")
    assert audit(conn, T)[0] is Verdict.CONTRADICTED


@pytest.mark.parametrize(
    ("call", "verdict"), [("2026-06-03", Verdict.UNPROVEN), ("2026-06-20", Verdict.CONTRADICTED)]
)
def test_an_approximate_date_reaches_the_calls_of_the_days_near_it(call: str, verdict: Verdict):
    text = f'On or about June 2, 2026, Marcus Reyes told DIAZ, "{QUOTE}".'
    conn = case(DAY, call, writer="orlov")
    assert audit(conn, text, words="On or about June 2, 2026")[0] is verdict


@pytest.mark.parametrize("start", ["20:55", "21:05"])
def test_a_call_under_way_at_the_claimed_minute_leaves_it_open(start: str):
    conn = other_call(f"ts_utc = '{DAY}T{start}:00Z', duration_s = 1800")
    text = f'On June 2, 2026, at 9:05 p.m., Marcus Reyes told DIAZ, "{QUOTE}".'
    at = (f"{DAY}T21:05", f"{DAY}T21:06")
    assert audit(conn, text, words="June 2, 2026, at 9:05 p.m.", hours=at)[0] is Verdict.UNPROVEN


@pytest.mark.parametrize("name", ["Big Time", "Whole Foods", "Time Bandit"])
def test_a_name_that_holds_a_word_for_time_is_still_a_name(name: str):
    conn = case(DAY, None)
    conn.execute("UPDATE persons SET name = ? WHERE id = 'person:diaz'", (name,))
    assert audit(conn, T.replace("DIAZ", name))[0] is Verdict.SUPPORTED


@pytest.mark.parametrize("name", ["Time Bandit", "Whole Foods", "Various Artists"])
def test_such_a_name_may_open_the_claim(name: str):
    conn = case(DAY, None)
    conn.execute("UPDATE persons SET name = ? WHERE id = 'person:reyes'", (name,))
    text = TOLD[3].replace("Marcus Reyes", name)
    assert audit(conn, text, who=(name,))[0] is Verdict.SUPPORTED


@pytest.mark.parametrize(
    "name", ["Time", "Over", "Whole", "Various", "Said", "An", "Reading", "DAY", "SAID", "HOLD"]
)
@pytest.mark.parametrize(
    "told",
    [
        "told {}",
        "told DIAZ and {}",
        "sent {}",
        "told {} via Signal",
        "told {} using Signal",
        "told DIAZ, {}, and ORLOV",
        "told DIAZ, ORLOV, and {}",
        "and {} told DIAZ",
        "told DIAZ ({})",
    ],
)
def test_somebody_the_case_does_not_know_by_such_a_name_is_refused(name: str, told: str):
    text = T.replace("told DIAZ", told.format(name))
    assert audit(case(DAY, None), text)[0] is Verdict.UNPROVEN


@pytest.mark.parametrize("ends", [("diaz", "orlov"), ("orlov", "diaz")])
def test_a_call_between_the_two_listeners_cannot_hold_the_speakers_words(ends: tuple[str, str]):
    text = T.replace("told DIAZ", "told DIAZ and ORLOV")
    conn = case(LATER, DAY)
    conn.execute("INSERT INTO message_recipients VALUES ('m1','a:orlov',NULL)")
    sides = [f"a:{e}" for e in ends]
    conn.execute("UPDATE calls SET from_account_id = ?, to_account_id = ?", sides)
    who = ("Marcus Reyes", "DIAZ", "ORLOV")
    assert audit(conn, text, who=who)[0] is Verdict.CONTRADICTED


@pytest.mark.parametrize(
    ("ends", "verdict"),
    [
        (("reyes", "diaz"), Verdict.UNPROVEN),
        (("diaz", "reyes"), Verdict.UNPROVEN),
        (("diaz", "orlov"), Verdict.CONTRADICTED),
    ],
)
def test_the_speaker_counts_when_the_time_row_names_the_listener_alone(
    ends: tuple[str, str], verdict: Verdict
):
    conn = case(LATER, DAY)
    sides = [f"a:{e}" for e in ends]
    conn.execute("UPDATE calls SET from_account_id = ?, to_account_id = ?", sides)
    assert audit(conn, T, time_names=("DIAZ",))[0] is verdict


@pytest.mark.parametrize("ends", [("reyes", "diaz"), ("reyes", "orlov"), ("diaz", "reyes")])
def test_words_told_to_two_people_may_have_been_said_to_either(ends: tuple[str, str]):
    text = T.replace("told DIAZ", "told DIAZ and ORLOV")
    who = ("Marcus Reyes", "DIAZ", "ORLOV")
    conn = case(LATER, DAY)
    conn.execute("INSERT INTO message_recipients VALUES ('m1','a:orlov',NULL)")
    sides = [f"a:{e}" for e in ends]
    conn.execute("UPDATE calls SET from_account_id = ?, to_account_id = ?", sides)
    assert audit(conn, text, who=who)[0] is Verdict.UNPROVEN
    conn.execute("DELETE FROM calls")
    assert audit(conn, text, who=who)[0] is Verdict.CONTRADICTED


@pytest.mark.parametrize("other", ["'a:orlov'", "NULL"])
def test_one_persons_call_on_somebody_elses_phone_is_still_their_call(other: str):
    conn = other_call(f"to_account_id = {other}")
    conn.execute("UPDATE accounts SET device_id = NULL")
    conn.execute("UPDATE accounts SET device_id = 'd' WHERE id = 'a:orlov'")
    text = f'On June 2, 2026, Marcus Reyes said, "{QUOTE}".'
    assert audit(conn, text, timed=False)[0] is Verdict.UNPROVEN


@pytest.mark.parametrize("tied", ["link", "stipulation", None])
def test_one_persons_call_on_their_own_phone_may_leave_their_side_blank(tied: str | None):
    conn = other_call("from_account_id = NULL, to_account_id = 'a:orlov', direction = 'outgoing'")
    conn.execute("UPDATE accounts SET device_id = NULL")
    if tied == "link":
        conn.execute("UPDATE accounts SET device_id = 'd' WHERE id = 'a:reyes'")
    elif tied == "stipulation":
        stipulate(conn, "person:reyes", "Marcus Reyes", "d")
    text = f'On June 2, 2026, Marcus Reyes said, "{QUOTE}".'
    want = Verdict.UNPROVEN if tied else Verdict.CONTRADICTED
    assert audit(conn, text, timed=False)[0] is want


def test_a_call_of_no_known_length_that_began_days_before_was_over():
    conn = other_call("ts_utc = '2026-05-30T12:00:00Z', duration_s = NULL")
    assert audit(conn, T)[0] is Verdict.CONTRADICTED


@pytest.mark.parametrize(
    "on",
    [
        "a Signal call",
        "a call",
        "a group call",
        "a video chat",
        "a phone chat",
        "a voice call, on Signal",
        "a voice note",
        "FaceTime",
    ],
)
@pytest.mark.parametrize("channels", [["Signal"], []])
def test_words_said_on_an_apps_call_are_not_typed_words(on: str, channels: list[str]):
    text = T.replace("2026, ", f"2026, on {on}, ")
    assert audit(case(LATER, DAY), text, channels=channels)[0] is Verdict.UNPROVEN
    if on not in ("a voice note", "FaceTime"):  # these are read by no check
        assert audit(case(LATER, None), text, channels=[])[0] is Verdict.CONTRADICTED


def test_an_app_beside_another_apps_call_still_says_typed():
    assert told_or_typed.names_a_message("REYES told DIAZ on Signal after a WhatsApp call")
    assert not told_or_typed.names_a_message("REYES told DIAZ on Signal calls")


@pytest.mark.parametrize("name", ["DAY", "PARTY", "HOLD"])
def test_a_stranger_in_capitals_is_refused_after_sent_and_at_the_start(name: str):
    sent = T.replace("told DIAZ", f"sent {name} a message")
    opens = f'{name} and Marcus Reyes told DIAZ, "{QUOTE}", on June 2, 2026.'
    for text in (sent, opens):
        assert audit(case(DAY, None), text)[0] is Verdict.UNPROVEN


@pytest.mark.parametrize(
    ("way", "open_"),
    [
        ("by call or text", True),
        ("by phone or text", True),
        ("by phone or Signal", True),
        ("by text or by phone", True),
        ("by text message or phone call", True),
        ("in calls or messages", True),
        ("in calls and messages", True),
        ("in a call or a text message", True),
        ("in a video group chat", True),
        ("in a phone message", False),
        ("by phone message", False),
        ("by text or phone message", False),
        ("by text", False),
    ],
)
def test_a_claim_that_leaves_open_whether_words_were_said_or_typed(way: str, open_: bool):
    text = f'On June 2, 2026, {way}, Marcus Reyes told DIAZ, "{QUOTE}".'
    assert told_or_typed.names_a_message(text.replace(QUOTE, "")) is not open_
    if open_:
        assert audit(case(LATER, DAY), text)[0] is Verdict.UNPROVEN


def test_called_or_texted_does_not_say_which():
    assert not told_or_typed.names_a_message("REYES called or texted DIAZ,")
    assert told_or_typed.names_a_message("REYES called and texted DIAZ,")


@pytest.mark.parametrize("way", ["a group phone chat", "a video group chat", "a group video chat"])
def test_a_group_chat_by_voice_is_a_group_call(way: str):
    conn = case(LATER, DAY)
    conn.execute("UPDATE calls SET from_account_id = 'a:reyes', to_account_id = 'a:orlov'")
    assert audit(conn, T.replace("2026, ", f"2026, in {way}, "))[0] is Verdict.UNPROVEN


@pytest.mark.parametrize("name", ["SAID", "ASKED", "DAY"])
def test_a_stranger_in_capitals_is_refused_before_the_message(name: str):
    for what in ("the message", "a Signal message,", "that"):
        text = f'On June 2, 2026, Marcus Reyes sent {name} {what} "{QUOTE}".'
        assert audit(case(DAY, None), text)[0] is Verdict.UNPROVEN
    known = f'On June 2, 2026, Marcus Reyes sent DIAZ the message "{QUOTE}".'
    assert audit(case(DAY, None), known, who=("Marcus Reyes", "DIAZ"))[0] is Verdict.SUPPORTED
    for word in ("THE", "ONE"):  # a word in capitals for its weight is nobody
        text = f"Marcus Reyes sent {word} message"
        assert word not in [text[a:b] for a, b in plain_sentence.names(text)]


@pytest.mark.parametrize("name", ["SAID", "ASKED"])
def test_a_stranger_in_capitals_is_refused_as_the_first_word(name: str):
    text = f'{name} asked Marcus Reyes, "{QUOTE}", on June 2, 2026.'
    assert audit(case(DAY, None), text)[0] is Verdict.UNPROVEN
    known = f'Marcus Reyes asked DIAZ, "{QUOTE}", on June 2, 2026.'
    assert audit(case(DAY, None), known, who=("Marcus Reyes", "DIAZ"))[0] is Verdict.SUPPORTED


LISTS = [SEVERAL_ON_A_SIDE_KEY, NO_SIDE_KEY]


def _named(key: str, *people: str) -> sqlite3.Connection:
    """The one call is REYES's to somebody else, or stored with no side, and the import lists all
    these people on it."""
    conn = case(LATER, DAY)
    ids = [f"a:{who}" for who in people]
    several = key == SEVERAL_ON_A_SIDE_KEY
    sides = ("a:reyes", "a:orlov") if several else (None, None)
    conn.execute("UPDATE calls SET from_account_id = ?, to_account_id = ?", sides)
    code = {a: hashlib.sha256(a.encode()).hexdigest()[:16] for a in ids}
    listed = {"callers": [code[ids[0]]], "callees": [code[a] for a in ids[1:]]}
    payload = {key: {"c1": listed if several else sorted(code.values())}}
    conn.execute(
        "INSERT INTO source_coverage (source_id, importer, importer_version, payload_json)"
        " VALUES ('s', 'ufdr', '1', ?)",
        (json.dumps(payload),),
    )
    return conn


@pytest.mark.parametrize("key", LISTS)
def test_a_call_whose_record_names_both_may_hold_the_words(key: str):
    verdict, why = audit(_named(key, "reyes", "orlov", "diaz"), T)
    assert verdict is Verdict.UNPROVEN and "c1" in why
    assert audit(_named(key, "reyes", "orlov"), T)[0] is Verdict.CONTRADICTED
    said = f'On June 2, 2026, DIAZ said, "{QUOTE}".'
    assert audit(_named(key, "reyes", "diaz"), said, who=("DIAZ",))[0] is Verdict.UNPROVEN


def _call(text: str = T, **set_: object) -> Verdict:
    """The verdict beside the one call, with these fields of its row changed."""
    conn = case(LATER, DAY)
    for column, value in set_.items():
        conn.execute(f"UPDATE calls SET {column} = ?", (value,))  # noqa: S608
    return audit(conn, text)[0]


def test_a_call_of_an_absurd_length_does_not_stop_the_audit():
    assert _call(duration_s=300_000_000_000) is Verdict.UNPROVEN
    assert _call(duration_s=300_000_000_000, ts_utc="2026-06-05T18:00:00Z") is Verdict.CONTRADICTED


def test_a_missed_call_the_day_before_was_not_under_way():
    before = {"ts_utc": "2026-06-01T18:00:00Z", "duration_s": None}
    assert _call(**before) is Verdict.UNPROVEN
    assert _call(**before, direction="missed") is Verdict.CONTRADICTED
    single = f'On June 2, 2026, Marcus Reyes said, "{QUOTE}".'
    assert _call(single, **before, direction="missed") is Verdict.CONTRADICTED


def test_a_group_call_may_be_one_whose_row_names_nobody():
    blank = {"from_account_id": None, "to_account_id": None}
    text = T.replace("2026, ", "2026, on a group call, ")
    assert _call(text, **blank) is Verdict.UNPROVEN
    assert _call(text, **blank, ts_utc="2026-06-05T18:00:00Z") is Verdict.CONTRADICTED
    missed = {"ts_utc": "2026-06-01T18:00:00Z", "duration_s": None, "direction": "missed"}
    assert _call(text, **blank, **missed) is Verdict.CONTRADICTED
    assert _call(T, **blank) is Verdict.CONTRADICTED


def test_an_app_after_the_phone_is_the_app_of_the_call():
    for way in ("by phone, on Signal", "over the phone via Signal"):
        assert _call(T.replace("2026, ", f"2026, {way}, ")) is Verdict.UNPROVEN
    assert not told_or_typed.names_a_message("by phone, on Signal, REYES told DIAZ")
    for typed in ("from his phone, on Signal", "on the phone, on Signal", "by phone, by text"):
        assert told_or_typed.names_a_message(f"{typed}, REYES told DIAZ")


def test_nobody_says_an_emoji_on_a_call(monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "QUOTE", "ok \N{THUMBS UP SIGN}")
    text = f'On June 2, 2026, Marcus Reyes told DIAZ, "{QUOTE}".'
    assert audit(case(LATER, DAY), text)[0] is Verdict.CONTRADICTED


@pytest.mark.parametrize(
    "sign", ["don\N{ACUTE ACCENT}t", "70\N{DEGREE SIGN}", "Coke\N{TRADE MARK SIGN}"]
)
def test_a_plain_sign_is_no_emoji(monkeypatch, sign: str):
    monkeypatch.setattr(sys.modules[__name__], "QUOTE", f"it is {sign} out here")
    text = f'On June 2, 2026, Marcus Reyes told DIAZ, "{QUOTE}".'
    assert audit(case(LATER, DAY), text)[0] is Verdict.UNPROVEN


def test_a_persons_name_does_not_say_the_words_were_typed():
    conn, name = case(LATER, DAY), "Signal Mike"
    conn.execute("UPDATE persons SET name = ? WHERE id = 'person:diaz'", (name,))
    text = f'On June 2, 2026, Marcus Reyes told {name}, "{QUOTE}".'
    assert audit(conn, text)[0] is Verdict.UNPROVEN
    typed = f'On June 2, 2026, Marcus Reyes told {name} on Signal, "{QUOTE}".'
    assert audit(conn, typed)[0] is Verdict.CONTRADICTED


def test_words_received_were_typed_and_words_of_a_call_received_were_not():
    got = f'On June 2, 2026, DIAZ received "{QUOTE}" from Marcus Reyes.'
    who = ("Marcus Reyes", "DIAZ")
    assert audit(case(LATER, DAY), got, who=who)[0] is Verdict.CONTRADICTED
    assert told_or_typed.names_a_message("DIAZ received        from REYES")
    assert not told_or_typed.names_a_message("DIAZ received a call from REYES, who told DIAZ")


@pytest.mark.parametrize("other", [("a:reyes", "a:orlov"), ("a:orlov", "a:diaz")])
def test_a_group_call_counts_whoever_else_its_row_names(other: tuple[str, str]):
    conn = case(LATER, DAY)
    conn.execute("UPDATE calls SET from_account_id = ?, to_account_id = ?", other)
    text = T.replace("2026, ", "2026, on a group call, ")
    assert audit(conn, text)[0] is Verdict.UNPROVEN
    assert audit(conn, T)[0] is Verdict.CONTRADICTED


def test_the_time_row_may_be_the_call_itself():
    text = T.replace("2026, ", "2026, on a call, ")
    for day, verdict in ((DAY, Verdict.UNPROVEN), (LATER, Verdict.CONTRADICTED)):
        conn = case(LATER, day, writer="orlov")
        assert audit(conn, text, call_row=True)[0] is verdict


def test_a_call_on_the_day_a_quoted_weekday_means_does_not_count():
    conn = case("2026-06-05", "2026-06-08", writer="orlov")
    conn.execute("UPDATE messages SET body = 'see you Monday'")
    said = {"quoted_text": "see you Monday", "person_ids": ["person:reyes"]}
    day = {"start_utc": "2026-06-08T00:00:00Z", "end_utc": "2026-06-09T00:00:00Z"}
    day |= {"tz": "UTC", "raw": "June 8, 2026"}
    data = LocalAssumptionFiller(
        FakeModel("{}"), conn, template="{claim} {paragraph} {templates} {channels}"
    ).data
    text = "Marcus Reyes told DIAZ       (June 8, 2026)."
    for template, held in (("weekday_date", False), ("record_time", True)):
        made = [Proposal("sender", said), Proposal(template, {**said, "window": day})]
        why = told_or_typed.maybe_spoken("claim:1", text, made, data, conn)
        assert (why is not None) is held


@pytest.mark.parametrize(
    "text",
    [
        T.replace("told DIAZ", "wrote to DIAZ via Signal Message"),
        T.replace("On June", "The Records show that on June"),
        T.replace("On June", "The Phone Records show that on June"),
        T.replace("On June", "The records show that On June"),
        T.replace("told DIAZ", "Told DIAZ"),
        T.replace("told DIAZ", "wrote To DIAZ Via Signal message"),
        T.replace("told DIAZ,", "sent a text to DIAZ SAYING"),
        T.replace("told DIAZ,", "told DIAZ, SAYING,"),
    ],
)
def test_a_thing_written_with_a_capital_is_nobodys_name(text: str):
    assert audit(case(DAY, None), text)[0] is Verdict.SUPPORTED


def test_by_text_beside_a_signal_message_is_not_tested():
    # "Text" is nobody's name there, but a Signal message is not one sent by text either
    text = T.replace("told DIAZ", "wrote to DIAZ by Text")
    assert audit(case(DAY, None), text)[0] is Verdict.UNPROVEN


def test_the_screens_say_that_typed_words_were_found():
    reason = audit(case(LATER, DAY), T)[1]
    assert "(m1)" in reason and "(c1)" in reason
    lead = pipeline.not_tested_reason([reason])
    assert lead.startswith(pipeline.MAYBE_SPOKEN) and "no record was searched" not in lead
    many = pipeline.not_tested_reason([*(f"refusal {n}" for n in range(6)), reason])
    assert many.startswith(f"{pipeline.MAYBE_SPOKEN} Refused: {reason[:40]}")
    assert "(and 3 more)" in many
    assert pipeline.not_tested_reason(["no person"]).startswith(pipeline.NOT_TESTED)

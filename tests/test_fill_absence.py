"""No contact between a phone and one other party, on synthetic case01 with a scripted model.

"There was no contact between the TARGET PHONE and (212) 555-0144": the phone written as a side
stands for that phone's own accounts on it, through its exact owner by confirmed stipulation (a
person whose accounts are exactly the phone's own), and never for whoever held it. Code reads
both sides from the claim's words, and the model's one party must be the one the claim writes.
Everything else is refused. Every value here is invented by the synthetic generator.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.audit._llm_json import prompt_body
from core.audit.assumption_filler import (
    LocalAssumptionFiller,
    Reject,
    calls_alone,
    count_op,
    one_absence_period,
)
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import CHECKS
from core.contracts import CheckOutcome, Claim, ClaimStatus, ClaimType
from core.review import actions
from eval.synthetic.generate import generate
from tests.checks.helpers import check, stipulate, text, window
from tests.fake_model import FakeModel

ROOT = Path(__file__).parents[1]
DRAFT = prompt_body((ROOT / "docs/prompts/assumptions.md").read_text("utf-8"))
PETROV, REYES, SMITH = "person:petrov", "person:reyes", "person:smith"
EXPERT = "expert:Test Expert"
AT = datetime(2026, 10, 26, 12, tzinfo=UTC)
JAKE = ["acct:item1:Phone:+12125550144", "acct:item1:SMS:+12125550144"]
MARC_WA = "acct:item1:WhatsApp:12125550122@s.whatsapp.net"


@pytest.fixture(scope="module")
def base(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("case01")
    db = out / "case01.db"
    generate(out, db)
    c = sqlite3.connect(db)
    actions.name_device(c, "dev:item1", ["TARGET PHONE"], EXPERT, lambda: AT)
    c.commit()
    c.close()
    return db


def _open(base: Path, tmp_path: Path, *, owner: bool = True) -> sqlite3.Connection:
    db = tmp_path / "case.db"
    shutil.copy(base, db)
    c = sqlite3.connect(db)
    if owner:
        stipulate(c, PETROV, "Daniel Petrov", "dev:item1")
        stipulate(c, REYES, "Marcus Reyes", "dev:item2")
    c.execute("PRAGMA foreign_keys = OFF")
    return c


@pytest.fixture
def conn(base, tmp_path):
    c = _open(base, tmp_path)
    yield c
    c.close()


def P(**kw) -> dict:  # noqa: N802
    base = dict(people=[], accounts=[], handles=[], phones=[], channels=[], quoted_text="",
                count=None, duration=None, window=None)  # fmt: skip
    return {"template_id": "no_contact", **base, **kw}


def W(as_written: str, start: str, end: str) -> dict:  # noqa: N802
    return {"as_written": as_written, "start": start, "end": end, "zone": "phone"}


def acc(as_written: str, app: str) -> dict:
    return {"as_written": as_written, "app": app}


def build(conn: sqlite3.Connection, claim_text: str, prop: dict, paragraph: str = ""):
    """The no_contact assumptions built for a claim of these words from this model answer,
    and the filler (for its drops)."""
    conn.execute("DELETE FROM govdoc_paragraphs WHERE id = 'para:abs'")
    if paragraph:
        conn.execute(
            "INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label, char_start,"
            " char_end, text) VALUES ('para:abs', 'gd', 1, 1, '1', 0, ?, ?)",
            (len(paragraph), paragraph),
        )
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": [prop]})), conn, template=DRAFT
    )
    c = Claim(id="X1", paragraph_id="para:abs", text=claim_text, claim_type=ClaimType.ABSENCE,
              status=ClaimStatus.ACCEPTED)  # fmt: skip
    made = TemplateAssumptionBuilder(filler).build(c)
    return [a for a in made if a.template_id == "no_contact"], filler


def run(conn: sqlite3.Connection, a):
    return CHECKS["absence"].run(a, conn)


def full_extraction(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE sources SET fidelity = 'full_extraction' WHERE kind != 'govdoc'")


# ---------------------------------------------------------------- the phone as a side


def test_a_number_on_no_app_is_searched_on_every_app_not_only_the_models(conn):
    # The model wrote the number on the call log's app; the claim names no app, so contact
    # with the number by SMS counts too (the adversary: a reading that searched one app and
    # missed contact on another).
    claim = (
        "There was no contact between the TARGET PHONE and (212) 555-0144 before March 12, 2026."
    )
    prop = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"],
             window=W("before March 12, 2026", "", "2026-03-12T00:00"))  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    p = a.params
    assert p.person_ids == (PETROV,), filler.drops
    assert p.account_ids == tuple(JAKE)  # the SMS account too, not only the model's Phone one
    assert p.device_ids == ("dev:item1",) and p.channels == ()
    assert a.text.endswith("Filled from the claim's wording.")
    r = run(conn, a)
    assert r.outcome is CheckOutcome.FAIL
    assert "every channel, calls included" in r.searched
    assert "on SMS" in r.detail  # found on an app the model did not write


def test_a_claim_naming_one_app_searches_only_that_app(conn):
    # On March 22, 2026 the phone has an SMS and a call with the number, and no WhatsApp.
    claim = (
        "There was no WhatsApp contact between the TARGET PHONE and (212) 555-0122 on"
        " March 22, 2026."
    )
    prop = P(accounts=[acc("(212) 555-0122", "WhatsApp")], phones=["TARGET PHONE"],
             channels=["WhatsApp"],
             window=W("on March 22, 2026", "2026-03-22T00:00", "2026-03-23T00:00"))  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    assert a.params.channels == ("WhatsApp",), filler.drops
    assert a.params.person_ids == (PETROV,) and a.params.account_ids == (MARC_WA,)
    # A curated report cannot show an absence: the finding says what was searched and why.
    r = run(conn, a)
    assert r.outcome is CheckOutcome.INCONCLUSIVE
    assert r.searched.startswith("Messages and calls on WhatsApp between")
    assert "item1" in r.searched and "window" in r.searched
    assert "curated report, which cannot show that something is absent" in r.detail
    assert "Not found does not mean there was no contact" in r.detail
    # A full extraction spanning the day: no WhatsApp record, so it holds.
    full_extraction(conn)
    r = run(conn, a)
    assert r.outcome is CheckOutcome.PASS, text(r)
    assert "Every source is a full extraction whose records span the window" in r.detail


def test_the_same_claim_on_every_app_finds_the_sms_and_the_call(conn):
    claim = "There was no contact between the TARGET PHONE and (212) 555-0122 on March 22, 2026."
    prop = P(accounts=[acc("(212) 555-0122", "Phone")], phones=["TARGET PHONE"],
             window=W("on March 22, 2026", "2026-03-22T00:00", "2026-03-23T00:00"))  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    assert MARC_WA in a.params.account_ids and a.params.channels == (), filler.drops
    full_extraction(conn)
    r = run(conn, a)
    assert r.outcome is CheckOutcome.FAIL
    assert "on SMS" in r.detail and "on Phone" in r.detail


def test_a_model_channel_named_only_by_the_phones_name_is_not_the_claims_scope(conn):
    # The model wrote channels ["Phone"]; "Phone" is in the claim only inside "the TARGET
    # PHONE", so the claim leaves every app open, and the SMS contact is found.
    claim = "There was no contact between the TARGET PHONE and (212) 555-0122 on March 22, 2026."
    prop = P(accounts=[acc("(212) 555-0122", "Phone")], phones=["TARGET PHONE"],
             channels=["Phone"],
             window=W("on March 22, 2026", "2026-03-22T00:00", "2026-03-23T00:00"))  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    assert a.params.channels == (), filler.drops
    full_extraction(conn)
    r = run(conn, a)
    assert r.outcome is CheckOutcome.FAIL
    assert "on SMS" in r.detail


def test_a_person_with_the_phone_is_the_phones_owner_and_that_person(conn):
    claim = "The TARGET PHONE never communicated with REYES over Telegram."
    prop = P(people=["REYES"], phones=["TARGET PHONE"], channels=["Telegram"])
    (a,), filler = build(conn, claim, prop)
    assert a.params.person_ids == (PETROV, REYES), filler.drops
    assert a.params.channels == ("Telegram",)
    assert a.params.window is not None and a.params.window.raw.startswith("never: from")
    assert run(conn, a).outcome is CheckOutcome.FAIL  # they wrote on Telegram


def test_an_address_on_the_app_the_claim_names(conn):
    # An app whose accounts are addresses (as Wickr's are), with one message each side of
    # 10:00 a.m. on March 22, 2026 (EDT).
    conn.executescript(
        "INSERT INTO accounts VALUES ('acct:item1:Wickr Pro:dan@example.com', 'item1', 'x',"
        " 'dev:item1', 'Wickr Pro', 'dan@example.com', NULL);"
        "INSERT INTO accounts VALUES ('acct:item1:Wickr Pro:kay@example.org', 'item1', 'x',"
        " NULL, 'Wickr Pro', 'kay@example.org', NULL);"
        "INSERT INTO threads VALUES ('thr:wickr', 'item1', 'x', 'dev:item1', 'Wickr Pro', NULL);"
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, ts_raw, body) VALUES ('msg:w1', 'item1', 'w1', 'thr:wickr',"
        " 'acct:item1:Wickr Pro:dan@example.com', 'outgoing', '2026-03-22T13:30:00Z', 'r', 'hi');"
        "INSERT INTO message_recipients VALUES ('msg:w1', 'acct:item1:Wickr Pro:kay@example.org',"
        " NULL);"
    )
    # The phone's own accounts gained one: its owner is still exactly those accounts.
    claim = (
        "On March 22, 2026, there was no Wickr contact between the TARGET PHONE and"
        " kay@example.org after 10:00 a.m. EDT."
    )
    prop = P(accounts=[acc("kay@example.org", "Wickr Pro")], phones=["TARGET PHONE"],
             channels=["Wickr Pro"],
             window=W("after 10:00 a.m. EDT", "2026-03-22T10:00", "2026-03-23T00:00"))  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    assert a.params.person_ids == (PETROV,), filler.drops
    assert a.params.account_ids == ("acct:item1:Wickr Pro:kay@example.org",)
    assert run(conn, a).outcome is CheckOutcome.INCONCLUSIVE  # 9:30 a.m. is outside the range
    conn.execute("UPDATE messages SET ts_utc = '2026-03-22T14:30:00Z' WHERE id = 'msg:w1'")
    assert run(conn, a).outcome is CheckOutcome.FAIL
    # Left on no app, the row gets the app the claim names: "Wickr" is the case's "Wickr Pro",
    # not an app the case lacks (CodeRabbit on #265).
    (b,), filler = build(conn, claim, {**prop, "channels": []})
    assert b.params.channels == ("Wickr Pro",), filler.drops
    assert run(conn, b).outcome is CheckOutcome.FAIL
    # An address with no app named never picks the app it is an account on.
    made, filler = build(
        conn,
        "There was no contact between the TARGET PHONE and kay@example.org before March 12, 2026.",
        P(accounts=[acc("kay@example.org", "Wickr Pro")], phones=["TARGET PHONE"]),
    )
    assert not made


# ---------------------------------------------------------------- refused, never guessed


def _refused(conn, claim: str, prop: dict, paragraph: str = "") -> list[str]:
    made, filler = build(conn, claim, prop, paragraph)
    assert not made, [a.text for a in made]
    return [d.reason for d in filler.drops]


C_NUMBER = "There was no contact between the TARGET PHONE and (212) 555-0144 before March 12, 2026."
P_NUMBER = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"])


def test_no_confirmed_owner_stipulation_refuses(base, tmp_path):
    c = _open(base, tmp_path, owner=False)
    try:
        assert any("no one person" in r for r in _refused(c, C_NUMBER, P_NUMBER))
        # A proposed stipulation is not ownership yet.
        stipulate(c, PETROV, "Daniel Petrov", "dev:item1")
        c.execute("UPDATE stipulations SET status = 'proposed'")
        assert _refused(c, C_NUMBER, P_NUMBER)
    finally:
        c.close()


def test_an_owner_with_accounts_beyond_the_phone_refuses(conn):
    # The owner's accounts would no longer be exactly the phone's own: an expert's link to an
    # account elsewhere would widen the phone's side.
    conn.execute(
        "INSERT INTO identity_links (id, account_id, person_id, status, tier, basis) VALUES"
        " ('link:x', 'acct:item2:Telegram:7001077', ?, 'confirmed', 'confirmed', 'test')",
        (PETROV,),
    )
    assert any("no one person" in r for r in _refused(conn, C_NUMBER, P_NUMBER))


def test_two_phones_refuse(conn):
    actions.name_device(conn, "dev:item2", ["SECOND PHONE"], EXPERT, lambda: AT)
    claim = (
        "There was no contact between the TARGET PHONE or the SECOND PHONE and (212) 555-0144"
        " before March 12, 2026."
    )
    _refused(conn, claim, P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"]))
    _refused(conn, claim, P(accounts=[acc("(212) 555-0144", "Phone")],
                            phones=["TARGET PHONE", "SECOND PHONE"]))  # fmt: skip


def test_a_phone_the_case_does_not_hold_refuses(conn):
    claim = (
        "There was no contact between the BURNER PHONE and (212) 555-0144 before March 12, 2026."
    )
    reasons = _refused(conn, claim, P(accounts=[acc("(212) 555-0144", "Phone")],
                                      phones=["BURNER PHONE"]))  # fmt: skip
    assert any("matches 0 devices" in r for r in reasons)
    # The model gave no phone, and the claim writes none the case holds: nothing is read.
    _refused(conn, claim, P(accounts=[acc("(212) 555-0144", "Phone")]))


def test_a_phone_and_nobody_else_stays_refused(conn):
    claim = "The TARGET PHONE had no WhatsApp contact on March 22, 2026."
    day = W("on March 22, 2026", "2026-03-22T00:00", "2026-03-23T00:00")
    _refused(conn, claim, P(phones=["TARGET PHONE"], channels=["WhatsApp"], window=day))
    # The model's one party is the phone's own owner: still only one side.
    _refused(conn, claim, P(people=["PETROV"], phones=["TARGET PHONE"], channels=["WhatsApp"],
                            window=day))  # fmt: skip


def test_the_phones_own_number_is_no_other_party(conn):
    claim = (
        "There was no contact between the TARGET PHONE and (212) 555-0111 before March 12, 2026."
    )
    reasons = _refused(conn, claim, P(accounts=[acc("(212) 555-0111", "Phone")],
                                      phones=["TARGET PHONE"]))  # fmt: skip
    assert any("phone's own accounts" in r for r in reasons), reasons


def test_the_models_party_must_be_the_claims(conn):
    # The model took REYES from the paragraph; the claim writes a number.
    reasons = _refused(conn, C_NUMBER, P(people=["REYES"], phones=["TARGET PHONE"]),
                       paragraph="REYES used the TARGET PHONE.")  # fmt: skip
    assert any("not the one party the claim writes" in r for r in reasons), reasons


@pytest.mark.parametrize(
    "claim",
    [
        # A name in another clause, or someone named through the party (Codex on #169).
        "There was no contact between the TARGET PHONE and (212) 555-0144 after REYES left.",
        "On March 22, 2026, there was no contact between the TARGET PHONE and (212) 555-0144"
        " after 10:00 a.m. while REYES was away.",
        "There was no contact between the TARGET PHONE and REYES's phone before March 12, 2026.",
        # A second party, a kind of contact or a direction the check does not read.
        "There was no contact between the TARGET PHONE, REYES and (212) 555-0144 before"
        " March 12, 2026.",
        "The TARGET PHONE never called (212) 555-0144.",
        "The TARGET PHONE never texted (212) 555-0144.",
        "The TARGET PHONE never sent anything to (212) 555-0144.",
        "The TARGET PHONE never communicated with (212) 555-0144 about the car.",
    ],
)
def test_wording_beyond_plain_contact_refuses(conn, claim):
    _refused(conn, claim, P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"]))


def test_a_wider_app_named_by_a_narrower_word_refuses(conn):
    # iOS "Native Messages" holds SMS too: "by iMessage" read on it would fail on texts.
    conn.executescript(
        "INSERT INTO accounts VALUES ('acct:item1:Native Messages:+12125550144', 'item1', 'x',"
        " NULL, 'Native Messages', '+12125550144', NULL);"
        "INSERT INTO threads VALUES ('thr:nm', 'item1', 'x', 'dev:item1', 'Native Messages',"
        " NULL);"
    )
    claim = "The TARGET PHONE never communicated by iMessage with (212) 555-0144."
    for prop in (
        P(phones=["TARGET PHONE"]),
        P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"]),
    ):
        # Refused whichever guard comes first: the word beyond the app's own name, or the
        # wider app itself.
        _refused(conn, claim, prop)


def _native_with_services(conn: sqlite3.Connection) -> None:
    """The phone's SMS app made iOS "Native Messages", which holds iMessage and SMS together,
    with every message stored as SMS but one iMessage with someone else (LEAPP 0.4.0,
    contracts and schema 0.10.0)."""
    conn.executescript(
        "UPDATE threads SET app = 'Native Messages' WHERE app = 'SMS';"
        "UPDATE accounts SET app = 'Native Messages' WHERE app = 'SMS';"
        "INSERT INTO message_services SELECT m.id, 'sms', 'SMS' FROM messages m"
        " JOIN threads t ON t.id = m.thread_id WHERE t.app = 'Native Messages';"
        "UPDATE message_services SET service = 'imessage', raw = 'iMessage' WHERE message_id ="
        " (SELECT s.message_id FROM message_services s JOIN messages m ON m.id = s.message_id"
        " WHERE m.sender_account_id NOT LIKE '%0144' ORDER BY s.message_id LIMIT 1);"
    )


EARLY_MARCH = W("between March 1 and March 10, 2026", "2026-03-01T00:00", "2026-03-11T00:00")


@pytest.mark.parametrize(
    ("word", "service", "outcome"),
    [("iMessages", "imessage", CheckOutcome.PASS), ("SMS", "sms", CheckOutcome.INCONCLUSIVE)],
)
def test_an_absence_on_one_stored_service_reads_that_service(conn, word, service, outcome):
    # The phone texted (212) 555-0144 by SMS in early March, never by iMessage. With the
    # service stored per message, "no iMessages" reads the iMessage rows alone and passes; the
    # texts iOS stored as "SMS" may be MMS, so "no SMS" is held open on them, never failed
    # (Grok review on #289); the other service never counts.
    _native_with_services(conn)
    full_extraction(conn)
    claim = (
        f"The TARGET PHONE did not exchange any {word} with (212) 555-0144 between March 1 and"
        " March 10, 2026."
    )
    prop = P(accounts=[acc("(212) 555-0144", "Native Messages")], phones=["TARGET PHONE"],
             window=EARLY_MARCH)  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    assert a.params.channels == (service,), filler.drops
    r = run(conn, a)
    assert r.outcome is outcome, text(r)


@pytest.mark.parametrize(
    ("claim", "app"),
    [
        (
            'The TARGET PHONE did not exchange any "urgent" iMessages with (212) 555-0144'
            " between March 1 and March 10, 2026.",
            "Native Messages",
        ),
        (
            'There was no "urgent" contact between the TARGET PHONE and (212) 555-0144 between'
            " March 1 and March 10, 2026.",
            "SMS",
        ),
    ],
)
def test_quoted_words_in_an_absence_are_refused(conn, claim, app):
    # A quoted word narrows the scope (a topic, a kind) and was read as blank, so the absence
    # check would fail on any message between the sides (CodeRabbit on #289).
    if app == "Native Messages":
        _native_with_services(conn)
    prop = P(accounts=[acc("(212) 555-0144", app)], phones=["TARGET PHONE"],
             window=EARLY_MARCH)  # fmt: skip
    reasons = _refused(conn, claim, prop)
    assert any("quotes words" in r for r in reasons), reasons


def test_quoted_words_in_a_service_absence_are_refused_with_both_sides_given(conn):
    # The model gives both sides, so code reads none, but the quoted word still narrows the
    # iMessages the check would read in full (CodeRabbit on #289); without it, it is filled.
    _native_with_services(conn)
    window = W("between March 1 and March 10, 2026", "2026-03-01T00:00", "2026-03-11T00:00")
    prop = P(people=["REYES"], accounts=[acc("(212) 555-0144", "Native Messages")],
             phones=["TARGET PHONE"], window=window)  # fmt: skip
    plain = (
        "On the TARGET PHONE, REYES did not exchange any iMessages with (212) 555-0144 between"
        " March 1 and March 10, 2026."
    )
    (a,), filler = build(conn, plain, prop)
    assert a.params.channels == ("imessage",), filler.drops
    quoted = plain.replace("any iMessages", 'any "urgent" iMessages')
    reasons = _refused(conn, quoted, prop)
    assert any("quotes words" in r for r in reasons), reasons


def test_a_second_period_after_throughout_is_refused(conn):
    # "as well as throughout the following month" is a second range the one window misses
    # (CodeRabbit on #289)
    _native_with_services(conn)
    prop = P(people=["REYES"], accounts=[acc("(212) 555-0144", "Native Messages")],
             phones=["TARGET PHONE"],
             window=W("on March 7, 2026", "2026-03-07T00:00", "2026-03-08T00:00"))  # fmt: skip
    claim = (
        "On the TARGET PHONE, REYES did not exchange any iMessages with (212) 555-0144 on"
        " March 7, 2026, as well as throughout the following month."
    )
    assert _refused(conn, claim, prop)


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize(
    ("words", "refused"),
    [
        ("any iMessages", None),
        ('any "urgent" iMessages', "quotes words"),
        ("any iMessages about the car", "says more than plain contact"),
    ],
)
def test_a_service_absence_with_no_app_given_reads_only_plain_words(conn, words, refused):
    # Both people given and no app: code puts the row on the iMessage service, and a quote or
    # a topic is a scope the absence check cannot keep (Claude review on #289). Before the
    # service was read, the app holding both services refused all three.
    _native_with_services(conn)
    prop = P(people=["REYES", "PETROV"], phones=["TARGET PHONE"], window=EARLY_MARCH)
    claim = (
        f"On the TARGET PHONE, REYES did not exchange {words} with PETROV between March 1 and"
        " March 10, 2026."
    )
    if refused is None:
        (a,), filler = build(conn, claim, prop)
        assert a.params.channels == ("imessage",), filler.drops
    else:
        reasons = _refused(conn, claim, prop)
        assert any(refused in r for r in reasons), reasons


def test_a_message_whose_service_is_not_stored_holds_the_absence_open(conn):
    # A message with the party whose service the source did not give may be an iMessage:
    # never taken as absent.
    _native_with_services(conn)
    full_extraction(conn)
    conn.execute("DELETE FROM message_services WHERE message_id = 'msg:item1:Chats!243'")
    claim = (
        "The TARGET PHONE did not exchange any iMessages with (212) 555-0144 between March 1"
        " and March 10, 2026."
    )
    prop = P(accounts=[acc("(212) 555-0144", "Native Messages")], phones=["TARGET PHONE"],
             window=EARLY_MARCH)  # fmt: skip
    (a,), _ = build(conn, claim, prop)
    r = run(conn, a)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    assert "msg:item1:Chats!243" in r.detail


# ---------------------------------------------------------------- readings that do not change


def test_two_real_parties_and_a_phone_keep_their_reading(conn):
    # The phone scopes the search; it is not a third party.
    claim = (
        "On the TARGET PHONE, there was no contact between PETROV and REYES between March 20"
        " and March 23, 2026."
    )
    prop = P(people=["PETROV", "REYES"], phones=["TARGET PHONE"],
             window=W("between March 20 and March 23, 2026", "2026-03-20T00:00",
                      "2026-03-24T00:00"))  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    assert a.params.person_ids == (PETROV, REYES) and not a.params.account_ids, filler.drops
    assert a.params.device_ids == ("dev:item1",)
    # A person and a number with the phone: the phone's owner is not added.
    claim = (
        "On the TARGET PHONE, there was no contact between REYES and (212) 555-0144 between"
        " March 20 and March 23, 2026."
    )
    prop = P(people=["REYES"], accounts=[acc("(212) 555-0144", "Phone")],
             phones=["TARGET PHONE"],
             window=W("between March 20 and March 23, 2026", "2026-03-20T00:00",
                      "2026-03-24T00:00"))  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    assert a.params.person_ids == (REYES,), filler.drops
    assert PETROV not in a.params.person_ids and a.params.device_ids == ("dev:item1",)


# ---------------------------------------------------------------- the check's own coverage


def test_a_party_with_no_account_on_the_named_app_is_never_a_pass(conn):
    # SMITH's only account is an SMS number: finding no Instagram contact with SMITH shows
    # nothing, even on a full extraction that spans the range.
    conn.execute("INSERT INTO persons VALUES (?, 'John Smith', 'expert:test')", (SMITH,))
    conn.execute(
        "INSERT INTO identity_links (id, account_id, person_id, status, tier, basis) VALUES"
        " ('link:s', 'acct:item1:SMS:+12125550182', ?, 'confirmed', 'confirmed', 'test')",
        (SMITH,),
    )
    full_extraction(conn)
    w = window(datetime(2026, 3, 1), datetime(2026, 3, 3))
    r = check(conn, "no_contact", person_ids=[PETROV, SMITH], channels=["Instagram"],
              device_ids=["dev:item1"], window=w)  # fmt: skip
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    assert "person:smith has no Instagram account in the searched sources" in r.detail
    # Every channel: SMITH's SMS account is searched, and the check reads as before.
    r = check(conn, "no_contact", person_ids=[PETROV, SMITH], device_ids=["dev:item1"],
              window=w)  # fmt: skip
    assert "has no" not in r.detail


# ---------------------------------------------------------------- calls alone (calls_alone)

MARCH_7 = W("on March 7, 2026", "2026-03-07T00:00", "2026-03-08T00:00")
MARCH_14 = W("on March 14, 2026", "2026-03-14T00:00", "2026-03-15T00:00")


def test_a_call_only_absence_reads_calls_and_never_the_texts(conn):
    # On March 7, 2026 the TARGET PHONE holds texts with (212) 555-0144 and no call. A claim
    # about calls alone is filled on the call channel alone: the texts neither fail it nor
    # keep it open (the adversary: a call-only claim read on every kind of contact).
    claim = "There were no calls between the TARGET PHONE and (212) 555-0144 on March 7, 2026."
    prop = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"],
             channels=["call"], window=MARCH_7)  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    p = a.params
    assert p.channels == ("call",), filler.drops
    assert p.person_ids == (PETROV,) and set(JAKE) <= set(p.account_ids)
    # A curated report cannot show an absence.
    r = run(conn, a)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    assert "Found none" in r.detail and "curated report" in r.detail
    full_extraction(conn)
    r = run(conn, a)
    assert r.outcome is CheckOutcome.PASS, text(r)
    assert r.searched.startswith("Calls on every app between")


def test_a_call_only_absence_never_reads_a_message_whose_app_is_named_call(conn):
    # A UFDR import may keep a source label "Call" as a message's app: such a text is still no
    # call, so it neither fails nor holds open a call-only absence (CodeRabbit on #287).
    claim = "There were no calls between the TARGET PHONE and (212) 555-0144 on March 7, 2026."
    prop = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"],
             channels=["call"], window=MARCH_7)  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    full_extraction(conn)
    # move one of the day's texts with the number into the window, on a thread labeled "Call"
    (mid, tid) = conn.execute(
        "SELECT m.id, m.thread_id FROM messages m JOIN accounts a ON a.id = m.sender_account_id"
        " WHERE a.identifier LIKE '%2125550144' ORDER BY m.ts_utc LIMIT 1"
    ).fetchone()
    conn.execute("UPDATE messages SET ts_utc = '2026-03-07T15:00:00Z' WHERE id = ?", (mid,))
    conn.execute("UPDATE threads SET app = 'Call' WHERE id = ?", (tid,))
    r = run(conn, a)
    assert r.outcome is CheckOutcome.PASS, text(r)


def test_a_call_only_absence_stays_open_on_a_call_naming_neither_side(
    conn: sqlite3.Connection,
) -> None:
    # A call on the TARGET PHONE that names no number (a voicemail row) may be the call the
    # claim says never happened: the absence stays open and names it (overseer, 2026-12-15).
    claim = "There were no calls between the TARGET PHONE and (212) 555-0144 on March 7, 2026."
    prop = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"],
             channels=["call"], window=MARCH_7)  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    full_extraction(conn)
    assert run(conn, a).outcome is CheckOutcome.PASS
    (sid,) = conn.execute("SELECT source_id FROM devices WHERE id = 'dev:item1'").fetchone()
    conn.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc, duration_s) VALUES ('call:item1:vm', ?, 'vm',"
        " 'dev:item1', 'Phone', NULL, NULL, 'unknown', '2026-03-07T15:00:00Z', 21)",
        (sid,),
    )
    r = run(conn, a)
    assert r.outcome is CheckOutcome.INCONCLUSIVE, text(r)
    assert "call:item1:vm" in r.record_ids and "Found none" not in r.detail


@pytest.mark.parametrize("said", ["never called", "placed no calls to"])
def test_an_absence_of_calls_one_side_placed_names_that_side(conn, said):
    # refused until filler 28, which names the side as called_by (core/audit/call_tally.py)
    claim = f"The TARGET PHONE {said} (212) 555-0144 on March 14, 2026."
    prop = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"],
             channels=["call"], window=MARCH_14)  # fmt: skip
    (a,), _ = build(conn, claim, prop)
    p = a.params
    assert p.channels == ("call",) and p.called_by == p.person_ids and len(p.person_ids) == 1
    r = run(conn, a)
    # the one call that day, 19:53 UTC: the phone placed it
    (cid,) = r.record_ids
    frm = conn.execute(
        "SELECT a.device_id, c.direction FROM calls c JOIN accounts a ON a.id = c.from_account_id"
        " WHERE c.id = ?",
        (cid,),
    ).fetchone()
    assert tuple(frm) == ("dev:item1", "outgoing") and r.outcome is CheckOutcome.FAIL, text(r)


def test_a_call_only_absence_fails_on_the_call(conn):
    # The TARGET PHONE logged a call with (212) 555-0144 on March 14, 2026 (19:53 UTC).
    claim = "The TARGET PHONE has no call history with (212) 555-0144 on March 14, 2026."
    prop = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"],
             window=MARCH_14)  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    assert a.params.channels == ("call",), filler.drops
    r = run(conn, a)
    assert r.outcome is CheckOutcome.FAIL, text(r)
    assert "Found 1 inside the window" in r.detail and "(call on Phone)" in r.detail
    assert "SMS" not in r.detail  # the day's texts are not contact the claim names


@pytest.mark.parametrize(
    "claim",
    [
        # one side of a call: the absence check reads calls both ways
        "There were no calls from (212) 555-0144 to the TARGET PHONE on March 14, 2026.",
        "The TARGET PHONE received no calls from (212) 555-0144 on March 14, 2026.",
        # a direction word away from "calls" (Claude review on #287)
        "There is no call record from (212) 555-0144 to the TARGET PHONE on March 14, 2026.",
        "The TARGET PHONE has no call history to (212) 555-0144 on March 14, 2026.",
        "There were no calls recorded from (212) 555-0144 on March 14, 2026.",
        "There were no outgoing calls between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
        # one kind of call: the call log keeps no kind
        "There were no missed calls between the TARGET PHONE and (212) 555-0144 on March 14, 2026.",
        "There were no video calls between the TARGET PHONE and (212) 555-0144 on March 14, 2026.",
        "There were no FaceTime calls between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
        # quoted, the kind or side still narrows the claim (CodeRabbit on #287)
        'There were no "missed" calls between the TARGET PHONE and (212) 555-0144 on'
        " March 14, 2026.",
        'There were no "outgoing" calls between the TARGET PHONE and (212) 555-0144 on'
        " March 14, 2026.",
        # calls and another kind of contact, or "by phone", which may be a text
        "There were no calls or texts between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
        "There was no contact by phone between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
        # calls and contact of any kind (CodeRabbit on #287)
        "There were no calls or communications between the TARGET PHONE and (212) 555-0144"
        " on March 14, 2026.",
        "There were no calls or other contact between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
        'There were no calls or "communications" between the TARGET PHONE and (212) 555-0144'
        " on March 14, 2026.",
        # a quoted app is masked where the claim's apps are read (CodeRabbit on #287)
        'There were no "Telegram" calls between the TARGET PHONE and (212) 555-0144 on'
        " March 14, 2026.",
        # a text message app, or the phone's own call app, beside calls (Claude review on #287)
        "There were no calls or SMS between the TARGET PHONE and (212) 555-0144 on March 14, 2026.",
        "There were no calls or iMessages between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
        "There were no calls in the Phone app between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
        "There were no telephone calls between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
        "There were no calls on Phone between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
        # "call" as a verb: one side of the call (Claude review on #287)
        "(212) 555-0144 did not call the TARGET PHONE on March 14, 2026.",
        "The TARGET PHONE did not call (212) 555-0144 on March 14, 2026.",
        "The TARGET PHONE never calls (212) 555-0144 on March 14, 2026.",
        # words between the helper and the verb: only a determiner or a number before a call
        # word reads as the noun (CodeRabbit on #287)
        "The TARGET PHONE did not at all call (212) 555-0144 on March 14, 2026.",
        "The TARGET PHONE did not even once call (212) 555-0144 on March 14, 2026.",
        # a first word "Call" may be an imperative verb: never read as the noun (CodeRabbit
        # on #287)
        "Call (212) 555-0144 from the TARGET PHONE on March 14, 2026: there were none.",
        # two months: the one window may not cover both
        "The TARGET PHONE has no call history with (212) 555-0144 in March 2026 or April 2026.",
        # a day and a month: the one window may not cover both
        "There were no calls between the TARGET PHONE and (212) 555-0144 on March 14, 2026 or"
        " in April 2026.",
        # a word beyond a call log's plain wording
        "There were no calls about the car between the TARGET PHONE and (212) 555-0144 on"
        " March 14, 2026.",
    ],
)
def test_a_call_absence_with_a_side_a_kind_or_more_words_is_refused(conn, claim):
    prop = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"],
             channels=["call"], window=MARCH_14)  # fmt: skip
    made, filler = build(conn, claim, prop)
    assert not any(a.params.channels == ("call",) for a in made), [a.text for a in made]


@pytest.mark.parametrize(
    "claim",
    [
        "There were no calls between the TARGET PHONE and (212) 555-0144 on March 7, 2026,"
        " March 14, 2026, or March 21, 2026.",
        "There was no contact between the TARGET PHONE and (212) 555-0144 on March 7, 2026,"
        " March 14, 2026, or March 21, 2026.",
        "There was no contact between the TARGET PHONE and (212) 555-0144 on March 7, 2026 or"
        " March 14, 2026.",
        # two whole ranges: the window reads one (CodeRabbit on #287)
        "There were no calls between the TARGET PHONE and (212) 555-0144 from March 7, 2026 to"
        " March 14, 2026 and March 21, 2026 to March 28, 2026.",
        "There was no contact between the TARGET PHONE and (212) 555-0144 from March 7, 2026 to"
        " March 14, 2026 and March 21, 2026 to March 28, 2026.",
        "There was no contact between the TARGET PHONE and (212) 555-0144 from March 7 to 14,"
        " 2026 and March 21 to 28, 2026.",
        # two days joined by "and", which `_DATE_RE` reads as one range (CodeRabbit on #287)
        "There were no calls between the TARGET PHONE and (212) 555-0144 on March 7 and"
        " March 14, 2026.",
        "There was no contact between the TARGET PHONE and (212) 555-0144 on March 7, 2026 and"
        " March 14, 2026.",
    ],
)
def test_an_absence_on_a_list_of_days_is_refused(conn, claim):
    # One window cannot cover a list of days: with the dates taken out as plain words, the
    # model's one day survived and a call on another listed day went unread (CodeRabbit on
    # #287). Only one date, or the two ends of one range, are a window's own words.
    prop = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"],
             window=MARCH_7)  # fmt: skip
    made, filler = build(conn, claim, prop)
    assert not any(a.template_id == "no_contact" for a in made), [a.text for a in made]


@pytest.mark.parametrize(
    "claim",
    [
        "PETROV had no contact with REYES on March 7, 2026 or March 14, 2026.",
        "PETROV had no contact with REYES on March 7 and March 14, 2026.",
        # a month beside the day (CodeRabbit on #287)
        "PETROV had no contact with REYES on March 7, 2026 or in April 2026.",
        "PETROV had no contact with REYES in March 2026 and in April 2026.",
        # a month without its year is a period too (CodeRabbit on #287)
        "PETROV had no contact with REYES in March 2026 and in April.",
        "PETROV had no contact with REYES on March 7, 2026 or in APRIL.",
        "PETROV had no contact with REYES on March 7, 2026 or in Apr.",
        "PETROV had no contact with REYES on March 7, 2026 or in april.",
        "PETROV had no contact with REYES on March 7, 2026 or in may.",
        "PETROV had no contact with REYES on March 7, 2026 or during march.",
        "PETROV had no contact with REYES on March 7, 2026 or may",
        "PETROV had no contact with REYES on March 7, 2026 or may.",
        "PETROV had no contact with REYES on March 7, 2026 or may this year.",
        "PETROV had no contact with REYES on March 7, 2026 or may in 2026.",
        "PETROV had no contact with REYES on March 7, 2026 or may in spring 2026.",
        "PETROV had no contact with REYES on March 7, 2026 or march on the 3rd.",
        "PETROV had no contact with REYES on March 7, 2026 or march on the third.",
        "PETROV had no contact with REYES on March 7, 2026 or march on Monday.",
        "PETROV had no contact with REYES on March 7, 2026 or march on the twenty-first.",
        "PETROV had no contact with REYES on March 7, 2026 or march on the eleventh.",
        "PETROV had no contact with REYES on March 7, 2026 or march on the last day.",
        "PETROV had no contact with REYES on March 7, 2026 or march on the next day.",
        "PETROV had no contact with REYES on March 7, 2026 or the fourteenth.",
        "PETROV had no contact with REYES on March 7 or on the twenty-first, 2026.",
        "PETROV had no contact with REYES on March 7, 2026 or the last day.",
        # a relative day, a loose weekday or a stray year (Claude review on #287)
        "PETROV had no contact with REYES on March 7, 2026 or the following day.",
        "PETROV had no contact with REYES on March 7, 2026, then the following day.",
        "PETROV had no contact with REYES on March 7, 2026 or the day after.",
        "PETROV had no contact with REYES on March 7, 2026, and again on Friday.",
        # a lone day beside a full date, or a relative weekend (Claude review on #287)
        "PETROV had no contact with REYES on March 7, 2026, and again on the 14th.",
        "PETROV had no contact with REYES on March 7, 2026, and also the 14th.",
        "PETROV had no contact with REYES on March 7, 2026 or the following weekend.",
        "PETROV had no contact with REYES on March 7, 2026 and the weekend after.",
        "PETROV had no contact with REYES on March 7, 2026 or 2027.",
        "PETROV had no contact with REYES in 2026 or 2027.",
        "PETROV had no contact with REYES on March 7, 2026, then, the following day.",
        "PETROV had no contact with REYES on March 7, 2026, or, again, the following day.",
        "PETROV had no contact with REYES on March 7, 2026 or in 2027-2028.",
        "PETROV had no contact with REYES on March 7, 2026 or in 2027 - 2028.",
        "PETROV had no contact with REYES in March 2026 on the 7th or the 14th.",
        "PETROV had no contact with REYES in March 2026 on the 7th.",
        "PETROV had no contact with REYES in March 2026, on the seventh or the fourteenth.",
        "PETROV had no contact with REYES in March 2026 on 7 or 14.",
        "PETROV had no contact with REYES in March 2026 on the seventh at noon.",
        "PETROV had no contact with REYES in March 2026 on the 7th only.",
        "PETROV had no contact with REYES in March 2026 on the 7th plus 14th.",
        "PETROV had no contact with REYES on March 7 or the 14th, 2026.",
        "PETROV had no contact with REYES on March 7 or on the 14th, 2026.",
        "PETROV had no contact with REYES on March 7, 2026 or march next year.",
        # day numbers listed before a month (CodeRabbit on #287)
        "PETROV had no contact with REYES on 7 and 14 March 2026.",
        "PETROV had no contact with REYES on the 7th, 14th or 21st of March 2026.",
        "PETROV had no contact with REYES on 7 or 14 March.",
        "PETROV had no contact with REYES on the seventh or fourteenth of March 2026.",
        "PETROV had no contact with REYES on the seventh as well as the fourteenth of March.",
        "PETROV had no contact with REYES on 7 as well as on 14 March 2026.",
        "PETROV had no contact with REYES on 7 plus 14 March 2026.",
        "PETROV had no contact with REYES on March 7, 2026 as well as the fourteenth.",
        "PETROV had no contact with REYES on March 7 along with the 14th, 2026.",
        "PETROV had no contact with REYES on the seventh, 14th and twenty-first of March.",
        "PETROV had no contact with REYES on March 7, 2026 and may of 2026.",
        # numeric dates are periods too (CodeRabbit on #287)
        "PETROV had no contact with REYES on 3/7/2026 as well as on 3/14/2026.",
        "PETROV had no contact with REYES on 2026-03-07 or 2026-03-14.",
        "PETROV had no contact with REYES on March 7, 2026 or 3/14/2026.",
        # a day number after a date (CodeRabbit on #287)
        "PETROV had no contact with REYES on March 7 or 14, 2026.",
        "PETROV had no contact with REYES on March 7, 14 and 21, 2026.",
    ],
)
def test_a_list_of_days_is_refused_when_the_model_names_both_sides(conn, claim):
    # Two parties the model gave skip `_absence_leftover`; the list of days is still refused,
    # never read on the one day the model picked (CodeRabbit on #287).
    made, filler = build(conn, claim, P(people=["PETROV", "REYES"], window=MARCH_7))
    assert not any(a.template_id == "no_contact" for a in made), [a.text for a in made]
    assert any("lists days" in d.reason for d in filler.drops), filler.drops


def test_a_party_named_like_a_month_is_not_a_second_period(conn):
    # REYES's alias APRIL is a name, not a month (CodeRabbit on #287); a month written beside
    # the day is still a second period.
    conn.execute(
        "INSERT INTO person_aliases (person_id, alias, created_by, created_at_utc)"
        " VALUES (?, 'APRIL', 'expert:test', '2026-10-30T00:00:00Z')",
        (REYES,),
    )
    try:
        prop = P(people=["PETROV", "APRIL"], window=MARCH_7)
        (a,), filler = build(conn, "PETROV had no contact with APRIL on March 7, 2026.", prop)
        assert a.params.person_ids == (PETROV, REYES), filler.drops
        for wording in (
            "PETROV had no contact with APRIL on March 7, 2026 or in May.",
            # the alias written as the month (CodeRabbit on #287)
            "PETROV had no contact with REYES on March 7, 2026 or in APRIL.",
            "PETROV had no contact with REYES on March 7, 2026 or around APRIL.",
            "PETROV had no contact with REYES on March 7, 2026 or about APRIL.",
        ):
            made, filler = build(conn, wording, P(people=["PETROV", "REYES"], window=MARCH_7))
            assert not made, [a.text for a in made]
    finally:
        conn.execute("DELETE FROM person_aliases WHERE alias = 'APRIL'")


@pytest.mark.parametrize(
    "claim",
    [
        "PETROV had no contact with REYES in March 2026.",
        "PETROV had no contact with REYES in April and May 2023.",
        "PETROV had no contact with REYES from March 7 to April 2, 2026.",
        "PETROV had no contact with REYES on March 7, 2026, and REYES may say otherwise.",
        "PETROV had no contact with REYES during the march on March 7, 2026.",
        "PETROV had no contact with REYES on March 7, 2026; REYES and PETROV may march later.",
        "PETROV had no contact with REYES in april and may 2023.",
        "PETROV had no contact with REYES between March 7 and 14, 2026.",
        "PETROV had no contact with REYES on March 7, 2026 at 14:00.",
        "PETROV had no contact with REYES on March 7, 2026, and this may show they were apart.",
        "PETROV had no contact with REYES on March 7, 2026, or may have called once.",
        "PETROV had no contact with REYES on 7 March 2026.",
        "PETROV had no contact with REYES on Saturday, March 7, 2026.",
        "There were no calls between the TARGET PHONE and (212) 555-2026 on March 7, 2026.",
        "There were no calls between the TARGET PHONE and 212 555 2026 on March 7, 2026.",
        "There were no calls between the TARGET PHONE and 212-555-2026 on March 7, 2026.",
        "There were no calls between the TARGET PHONE and (212) 555  2026 on March 7, 2026.",
        "There were no calls between the TARGET PHONE and +44 20 7946 2026 on March 7, 2026.",
        "PETROV had no contact with REYES in March 2026 before the first call.",
        "PETROV had no contact with REYES in March 2026, as the 1st report confirms.",
        "PETROV had no contact with REYES in March 2026 on the 1st report.",
        "PETROV had no contact with REYES on the 7th of March 2026.",
        "PETROV had no contact with REYES between the 7th and the 14th of March 2026.",
        "There were no calls between the TARGET PHONE and +1 212.555.2026 on March 7, 2026.",
        "PETROV had no contact with REYES on March 7, 2026, two days after the seizure.",
        "PETROV had no contact with REYES in 2026.",
        "PETROV had no contact with REYES from March 7, 2025 to March 14, 2026.",
        "PETROV had no contact with REYES on March 7, 2026, and the last call was later.",
        "PETROV had no contact with REYES on March 7, 2026, and this may in fact show it.",
        "PETROV had no contact with REYES on March 7, 2026, and this may actually show it.",
        "PETROV had no contact with REYES on March 7, 2026, and was told to march to the station.",
        "PETROV had no contact with REYES on March 7, 2026, then was told to march on with them.",
        "PETROV had no contact with REYES on March 7, 2026, then was told to march on past it.",
        "PETROV had no contact with REYES between 7 and 14 March 2026.",
        "PETROV had no contact with REYES between the seventh and fourteenth of March 2026.",
        "PETROV had no contact with REYES on 3/7/2026.",
        "PETROV had no contact with REYES from 3/7/2026 to 3/14/2026.",
        "PETROV had no contact with REYES between 3/7/2026 and 3/14/2026.",
        "PETROV had no contact with 212-555-0144 on March 7, 2026.",
        # an hour range is one period (CodeRabbit on #287)
        "PETROV had no contact with REYES between 2 and 3 p.m. on March 7, 2026.",
        "PETROV had no contact with REYES from 9 to 11 am on March 7, 2026.",
    ],
)
def test_one_period_stays_one_period(claim):
    # One month with its year, one run of months with one year, one range across months, and
    # the verbs "may" and "march" are one period (`one_absence_period`).
    assert one_absence_period(claim)


@pytest.mark.parametrize(
    "span",
    [
        "from March 7, 2026 to March 14, 2026",
        "between March 7, 2026 and March 14, 2026",
        "between March 7 and March 14, 2026",
    ],
)
def test_an_absence_over_a_two_date_range_reads_the_whole_range(conn, span):
    claim = f"There was no contact between the TARGET PHONE and (212) 555-0144 {span}."
    prop = P(accounts=[acc("(212) 555-0144", "Phone")], phones=["TARGET PHONE"],
             window=MARCH_7)  # fmt: skip
    (a,), filler = build(conn, claim, prop)
    assert a.params.window.raw == span, filler.drops


@pytest.mark.parametrize(
    "claim",
    [
        'There were no "calls" between the TARGET PHONE and (212) 555-0144 on March 7, 2026.',
        'There were no "texts" between the TARGET PHONE and (212) 555-0144 on March 7, 2026.',
    ],
)
def test_a_quoted_kind_of_contact_never_makes_an_absence_of_every_kind(conn, claim):
    # With no parties or channels from the model, `_absence_parties` reads the claim; with
    # the quoted noun blanked it read as contact of every kind, so a text that day would fail
    # a claim about calls (CodeRabbit on #287).
    made, filler = build(conn, claim, P(phones=["TARGET PHONE"], window=MARCH_7))
    assert not any(a.template_id == "no_contact" for a in made), [a.text for a in made]


@pytest.mark.parametrize("kind", ["calls", "texts"])
def test_a_quoted_kind_between_two_named_parties_is_refused(conn, kind):
    # The model names both sides and no channel, so `_absence_parties` never runs: the kind
    # guard on every absence row must still read the quoted word (CodeRabbit on #287).
    claim = f'PETROV had no "{kind}" with REYES on March 14, 2026.'
    made, filler = build(conn, claim, P(people=["PETROV", "REYES"], window=MARCH_14))
    assert not any(a.template_id == "no_contact" for a in made), [a.text for a in made]


def test_a_call_log_month_is_plain_only_when_it_is_the_claims_one_period(conn):
    # One month is the window `_window` reads; two, or a month beside a day, may be two
    # ranges one window does not cover, so their words stay and the claim says more than plain
    # contact (CodeRabbit on #287).
    _, filler = build(conn, "x", P())
    one = "The TARGET PHONE has no call history with (212) 555-0144 in March 2026."
    two = "The TARGET PHONE has no call history with (212) 555-0144 in March 2026 or April 2026."
    party = [(m.start(), m.end()) for m in re.finditer(r"\(212\) 555-0144", one)]
    assert not filler._absence_leftover(one, "dev:item1", party, calls=True)
    assert filler._absence_leftover(two, "dev:item1", party, calls=True)
    day = "There were no calls with (212) 555-0144 on March 14, 2026 or in April 2026."
    party = [(m.start(), m.end()) for m in re.finditer(r"\(212\) 555-0144", day)]
    assert filler._absence_leftover(day, "dev:item1", party, calls=True)


@pytest.mark.parametrize(
    ("claim", "people", "accounts"),
    [
        # a topic: `_absence_parties` would refuse its words (CodeRabbit on #287)
        ("PETROV had no calls about the car with REYES on March 14, 2026.",
         ["PETROV", "REYES"], []),
        # a number the model put on one app: another app's calls with it unread
        ("PETROV had no calls with (212) 555-0144 on March 14, 2026.",
         ["PETROV"], [acc("(212) 555-0144", "Phone")]),
    ],
)  # fmt: skip
def test_a_call_only_absence_on_two_sides_the_model_gave_is_refused(conn, claim, people, accounts):
    # Both sides from the model skip `_absence_parties`, which reads the claim's words and a
    # number on every app's calls, so no call-only absence is filled on them.
    prop = P(people=people, accounts=accounts, channels=["call"], window=MARCH_14)
    made, filler = build(conn, claim, prop)
    assert not made, [a.text for a in made]
    assert any("only on the two sides the claim writes" in d.reason for d in filler.drops), [
        d.reason for d in filler.drops
    ]


def test_a_count_of_calls_from_one_side_is_not_call_only():
    # "all from X" names one side; a call-only count reads calls both ways (Claude review
    # on #287)
    assert not calls_alone(
        "The TARGET PHONE logged four calls, all from (212) 555-0144, on March 14, 2026."
    )
    assert calls_alone(
        "There were no calls between the TARGET PHONE and (212) 555-0144 from March 7 to"
        " March 14, 2026."
    )


def test_a_weekday_alias_is_a_name_not_a_day():
    # REYES's alias FRIDAY is a party name, not a second day (CodeRabbit on #287)
    claim = "PETROV had no contact with FRIDAY on March 7, 2026."
    start = claim.index("FRIDAY")
    assert one_absence_period(claim, [(start, start + len("FRIDAY"))])
    assert not one_absence_period(
        "PETROV had no contact with REYES on March 7, 2026, and on Friday."
    )
    # the alias written again after a dating word may be the day (CodeRabbit on #287)
    claim = "PETROV had no contact with FRIDAY on March 7, 2026, and on FRIDAY."
    spans = [(i, i + len("FRIDAY")) for i in (claim.index("FRIDAY"), claim.rindex("FRIDAY"))]
    assert not one_absence_period(claim, spans)


def test_a_weekday_alias_after_a_dating_word_is_refused_with_model_parties(conn):
    # FRIDAY is REYES's alias; with both parties given by the model, `_absence_leftover` is
    # skipped and the second FRIDAY may still name a day (CodeRabbit on #287).
    conn.execute(
        "INSERT INTO person_aliases (person_id, alias, created_by, created_at_utc)"
        " VALUES (?, 'FRIDAY', 'expert:test', '2026-10-30T00:00:00Z')",
        (REYES,),
    )
    try:
        prop = P(people=["PETROV", "FRIDAY"], window=MARCH_7)
        (a,), filler = build(conn, "PETROV had no contact with FRIDAY on March 7, 2026.", prop)
        assert a.params.person_ids == (PETROV, REYES), filler.drops
        for wording in (
            "PETROV had no contact with FRIDAY on March 7, 2026, and on FRIDAY.",
            "PETROV had no contact with FRIDAY on March 7, 2026 or FRIDAY.",
            "PETROV had no contact with FRIDAY on March 7, 2026, or around FRIDAY.",
            "PETROV had no contact with FRIDAY on March 7, 2026, or about FRIDAY.",
        ):
            made, filler = build(conn, wording, P(people=["PETROV", "FRIDAY"], window=MARCH_7))
            assert not any(m.template_id == "no_contact" for m in made), [m.text for m in made]
    finally:
        conn.execute("DELETE FROM person_aliases WHERE alias = 'FRIDAY'")


def test_a_date_range_after_extra_spaces_stays_call_only():
    # extra spaces never turn "from March 7" into a side (CodeRabbit on #287)
    assert calls_alone(
        "There were no calls between the TARGET PHONE and (212) 555-0144 from  March 7 to"
        "  March 14, 2026."
    )
    assert not calls_alone("There were no calls from  (212) 555-0144 on March 14, 2026.")


@pytest.mark.parametrize(
    "claim",
    [
        "On March 12, 2026, the TARGET PHONE initiated two calls with (212) 555-0199.",
        "On March 12, 2026, the TARGET PHONE originated two calls with (212) 555-0199.",
        "On March 12, 2026, PETROV took two calls with (212) 555-0199.",
        "On March 12, 2026, PETROV picked up two calls with (212) 555-0199.",
        "On March 12, 2026, PETROV accepted two calls with (212) 555-0199.",
        "On March 12, 2026, PETROV ignored two calls with (212) 555-0199.",
        "On March 12, 2026, PETROV attempted two calls with (212) 555-0199.",
        "On March 12, 2026, PETROV had two connected calls with (212) 555-0199.",
    ],
)
def test_a_verb_for_one_side_of_a_call_is_not_call_only(claim):
    # what one side did with a call is not every call both ways (Claude review on #287)
    assert not calls_alone(claim)
    with pytest.raises(Reject):
        count_op(claim, 2)


def test_an_hour_range_on_one_day_fills_with_model_parties_and_a_second_day_does_not(conn):
    # "between 2 and 3 p.m." is one clock range, not a day "3"; "and again on the 14th" is
    # still a second day (CodeRabbit on #287)
    hour = W("between 2 and 3 p.m. on March 7, 2026", "2026-03-07T14:00", "2026-03-07T15:00")
    claim = "PETROV had no contact with REYES between 2 and 3 p.m. on March 7, 2026."
    made, filler = build(conn, claim, P(people=["PETROV", "REYES"], window=hour))
    assert any(m.template_id == "no_contact" for m in made), [d.reason for d in filler.drops]
    claim = "PETROV had no contact with REYES on March 7, 2026, and again on the 14th."
    made, filler = build(conn, claim, P(people=["PETROV", "REYES"], window=MARCH_7))
    assert not any(m.template_id == "no_contact" for m in made), [m.text for m in made]

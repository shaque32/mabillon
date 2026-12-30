"""Who the claim itself says wrote the quoted words (core/audit/named_writer.py): a sender row is
kept only when the claim's own words say that its party wrote them. Synthetic; no model."""

from __future__ import annotations

import re

import pytest

from core.audit.named_writer import writers
from core.contracts import ClaimType, Verdict
from tests.test_told_or_typed import (
    DAY,
    QUOTE,
    FakeModel,
    LocalAssumptionFiller,
    audit,
    case,
    claim,
)

Q = f'"{QUOTE}"'
REYES, DIAZ = "Marcus Reyes", "DIAZ"
ON = "On June 2, 2026,"
BOTH = (REYES, DIAZ)


def _writers(text: str) -> set[str]:
    at = text.index(Q)
    parties = [m.span() for m in re.finditer(f"{REYES}|{DIAZ}|ORLOV|@north", text)]
    return {text[s:e] for s, e in writers(text, (at, at + len(Q)), parties)}


@pytest.mark.parametrize(
    "text",
    [
        f"{ON} DIAZ wrote {Q}.",
        f"{ON} ORLOV, DIAZ asked, {Q}.",
        f"{ON} ORLOV said DIAZ stated {Q}.",
        f"{ON} DIAZ told ORLOV on Signal, {Q}.",
        f"{ON} DIAZ texted ORLOV and then asked, {Q}.",
        f"{ON} DIAZ used the TARGET PHONE to send ORLOV a message reading {Q}.",
        f"{ON} DIAZ, who last wrote {Q}, was home.",
        f"{ON} DIAZ's Signal message to ORLOV read {Q}.",
        f"{ON} ORLOV read DIAZ's {Q} message.",
        f"{ON} ORLOV received a message from DIAZ reading {Q}.",
        f"{ON} ORLOV got {Q} from DIAZ.",
        f"{Q} was sent to ORLOV by DIAZ {ON}",
        f"{Q}, wrote DIAZ on June 2, 2026.",
        f"{Q}, DIAZ wrote on June 2, 2026.",
        f"The message {Q}, which DIAZ sent on June 2, 2026, was short.",
        f"By asking {Q}, DIAZ meant that ORLOV was late.",
        f"{ON} DIAZ, after a call, wrote {Q}.",
        f"{ON} DIAZ, an associate of ORLOV, wrote {Q}.",
        f"{ON} ORLOV's phone shows a message from DIAZ reading {Q}.",
        f"{ON} the message {Q} was received by ORLOV from DIAZ.",
        f"DIAZ: {Q}",
    ],
)
def test_the_forms_that_name_the_writer(text: str):
    assert _writers(text) == {DIAZ}


@pytest.mark.parametrize(
    "text",
    [
        f"{ON} DIAZ knew of {Q}.",
        f"{ON} the first message between DIAZ and ORLOV, {Q}, was short.",
        f"{ON} DIAZ's brother wrote {Q}.",
        f"{ON} an associate of DIAZ wrote {Q}.",
        f"{ON} the man who called DIAZ wrote {Q}.",
        f"{ON} DIAZ replied to the message {Q}.",
        f"{ON} DIAZ asked about the message {Q}.",
        f"{ON} DIAZ's phone received a message reading {Q}.",
        f"{ON} the message {Q} was received by DIAZ.",
        f"{ON} the message {Q} asked DIAZ for more.",
        f"{ON} DIAZ told agents that {Q} was his brother's message.",
        f"By reading {Q}, DIAZ learned the amount.",
    ],
)
def test_any_other_wording_names_nobody(text: str):
    assert _writers(text) == set()


def test_two_writers_are_both_read():
    for text in (
        f"{ON} DIAZ and ORLOV wrote {Q}.",
        f"{ON} DIAZ (212-555-0111) and ORLOV wrote {Q}.",
        f"{ON} {Q} was sent by DIAZ and ORLOV.",
        f"{ON} DIAZ and ORLOV's message read {Q}.",
    ):
        assert _writers(text) == {DIAZ, "ORLOV"}
    assert _writers(f"{ON} DIAZ, using the account @north, wrote {Q}.") == {DIAZ, "@north"}


@pytest.mark.parametrize("act", ["asked", "wrote", "told", "said"])
@pytest.mark.parametrize("row", [BOTH, BOTH[::-1]])
def test_the_one_written_to_may_stand_first(act: str, row: tuple[str, str]):
    """Claude duet on #399: supported by Reyes's own message, though DIAZ is said to write."""
    for text in (
        f"{ON} {REYES}, DIAZ {act}, {Q}.",
        f"{REYES}, DIAZ {act} on June 2, 2026, {Q}.",
    ):
        conn = case(DAY, None)
        assert audit(conn, text, who=row, time_names=BOTH)[0] is not Verdict.SUPPORTED, text
        conn = case(DAY, None, writer="diaz")
        assert audit(conn, text, who=row, time_names=BOTH)[0] is not Verdict.CONTRADICTED, text


def test_one_message_never_supports_two_writers():
    for row in (BOTH, BOTH[::-1]):
        text = f"{ON} DIAZ and {REYES} wrote {Q}."
        assert audit(case(DAY, None), text, who=row, time_names=BOTH)[0] is Verdict.UNPROVEN


def test_what_somebody_said_another_wrote_is_the_others():
    text = f"{ON} DIAZ said {REYES} stated {Q}."
    conn = case(DAY, None, writer="diaz")
    assert audit(conn, text, who=(DIAZ, REYES), time_names=BOTH)[0] is not Verdict.SUPPORTED


def test_the_right_writer_is_still_supported():
    text = f"{ON} {REYES} asked DIAZ, {Q}."
    assert audit(case(DAY, None), text, who=BOTH, time_names=BOTH)[0] is Verdict.SUPPORTED
    text = f"{ON} DIAZ, {REYES} wrote, {Q}."
    assert audit(case(DAY, None), text, who=BOTH, time_names=BOTH)[0] is Verdict.SUPPORTED


@pytest.mark.parametrize("writer", ["reyes", "diaz"])
@pytest.mark.parametrize("account", ["Kay R", '"Kay R"', "(212) 555-1110"])
def test_an_account_beside_the_writer_must_be_the_writers(account: str, writer: str):
    """The account is Reyes's by an expert's link, so neither person's message tests the claim."""
    for text in (
        f"{ON} DIAZ sent {Q} from {account}.",
        f"{ON} DIAZ used {account} to send {Q}.",
        f"{ON} DIAZ, using {account}, wrote {Q}.",
        f"DIAZ ({account}) wrote {Q}.",
    ):
        for who in ((DIAZ,), BOTH, BOTH[::-1]):
            conn = case(DAY, None, writer=writer)
            conn.execute("UPDATE accounts SET display_name='Kay R' WHERE id='a:reyes'")
            assert audit(conn, text, who=who)[0] is Verdict.UNPROVEN, (text, who)


def test_the_writers_own_account_keeps_the_claim_tested():
    text = f"{ON} DIAZ sent {Q} from (212) 555-2220."
    conn = case(DAY, None, writer="diaz")
    assert audit(conn, text, who=(DIAZ,))[0] is Verdict.SUPPORTED


def test_a_message_only_answered_is_not_read_as_the_writers():
    for text in (
        f"DIAZ wrote back to a message from {REYES}, {Q}.",
        f"DIAZ asked about a message from {REYES}, {Q}.",
        f"DIAZ wrote {Q} after a message from {REYES}.",
    ):
        assert REYES not in _writers(text), text


def test_jr_after_a_name_is_read_with_it():
    for text in (
        f"{ON} DIAZ Jr. sent {REYES} III the message {Q}.",
        f"{ON} DIAZ, Jr., wrote {REYES}, {Q}.",
    ):
        assert _writers(text) == {DIAZ}, text


def test_a_person_whose_name_ends_in_jr_is_one_name():
    conn = case(DAY, None)
    conn.execute("UPDATE persons SET name='Marcus Reyes Jr.' WHERE id='person:reyes'")
    text = f"{ON} Marcus Reyes Jr. sent DIAZ the message {Q}."
    assert audit(conn, text, who=("Marcus Reyes Jr.", DIAZ))[0] is Verdict.SUPPORTED


# The review of #404: each was a wrong verdict, on main too, or a right one that was lost
OWN, ORLOVS = "(212) 555-2220", "(212) 555-3330"


def _diaz_wrote_reyes(writer: str = "diaz"):
    conn = case(DAY, None, writer=writer)
    conn.execute("UPDATE message_recipients SET account_id='a:reyes'")
    return conn


@pytest.mark.parametrize("word", ["via", "on", "at"])
def test_an_account_after_via_is_one_of_the_two_named(word: str):
    conn = _diaz_wrote_reyes()
    text = f"{ON} DIAZ wrote {REYES} {word} {ORLOVS}, {Q}."
    assert audit(conn, text, who=(DIAZ, REYES))[0] is Verdict.UNPROVEN
    for number in (OWN, "(212) 555-1110"):  # his own, or the one he wrote to
        text = f"{ON} DIAZ wrote {REYES} {word} {number}, {Q}."
        assert audit(conn, text, who=(DIAZ, REYES))[0] is Verdict.SUPPORTED, text


@pytest.mark.parametrize(
    "text",
    [
        f"{ON} DIAZ exchanged messages with {REYES}, {Q}.",
        f"{ON} DIAZ spoke with {REYES}, {Q}.",
        f"{ON} DIAZ called {REYES}, {Q}.",
        f"DIAZ replied to {Q}.",
        f"DIAZ asked about {Q}.",
        f"DIAZ wrote in reply to {Q}.",
        f"DIAZ wrote {REYES} in response to {Q}.",
        f"DIAZ replied back to {Q}.",
        f"DIAZ replied to {REYES}'s {Q}.",
        f"DIAZ sent a text and the reply read {Q}.",
        f"DIAZ sent {REYES} a text and received the reply {Q}.",
        f"DIAZ sent a text and the answer was {Q}.",
        f"DIAZ sent a photo and the message back read {Q}.",
        f"A friend sent {Q}, which DIAZ answered.",
        f"A friend sent {Q}, which DIAZ sent on.",
        f"After {Q}, DIAZ replied.",
        f"In reply to {Q}, DIAZ wrote.",
        f"Upon receiving {Q}, DIAZ replied.",
    ],
)
def test_contact_and_answered_words_name_no_writer(text: str):
    assert DIAZ not in _writers(text)
    for writer in ("diaz", "reyes"):
        conn = case(DAY, None, writer=writer)
        assert audit(conn, text, who=(DIAZ,), time_names=BOTH)[0] is Verdict.UNPROVEN


def test_what_somebody_was_asked_to_do_is_the_askers_words():
    assert _writers(f"{ON} DIAZ asked ORLOV on Signal to {Q}.") == {DIAZ}


def test_a_writer_named_with_his_number_is_read():
    for text in (
        f"{ON} DIAZ at {{}} wrote {REYES}, {Q}.",
        f"{ON} DIAZ, {{}}, wrote {REYES}, {Q}.",
        f"{ON} DIAZ, phone number {{}}, wrote {REYES}, {Q}.",
        f"The message {Q} was sent by DIAZ from {{}} on June 2, 2026.",
    ):
        conn = _diaz_wrote_reyes()
        both = (DIAZ, REYES) if REYES in text else (DIAZ,)
        assert audit(conn, text.format(OWN), who=both)[0] is Verdict.SUPPORTED, text
        for writer in ("diaz", "reyes", "orlov"):
            conn = _diaz_wrote_reyes(writer)
            assert audit(conn, text.format(ORLOVS), who=both)[0] is Verdict.UNPROVEN, text


def test_an_account_named_after_the_writer_and_the_quote_must_be_his():
    for text in (f"The message {Q} was sent by DIAZ using {ORLOVS}.", f"DIAZ, {ORLOVS} wrote {Q}."):
        for writer in ("diaz", "reyes", "orlov"):
            conn = case(DAY, None, writer=writer)
            assert audit(conn, text, who=(DIAZ,))[0] is Verdict.UNPROVEN, text


def test_another_quoted_message_never_drops_the_claim():
    conn = case(DAY, None, writer="diaz")
    conn.execute("INSERT INTO persons VALUES ('person:c','THE COURIER','expert:t')")
    text = f'{ON} {REYES} wrote DIAZ, {Q} and "the courier is late".'
    assert audit(conn, text, who=BOTH)[0] is Verdict.CONTRADICTED


# A second review of #404
@pytest.mark.parametrize("what", ["phone", "Signal account"])
def test_a_message_from_another_persons_phone_is_not_the_writers_to_test(what: str):
    for text in (
        f"{ON} DIAZ sent {REYES} {Q} from ORLOV's {what}.",
        f"{ON} DIAZ wrote {REYES} from ORLOV's {what}, {Q}.",
        f"{ON} DIAZ wrote {REYES} on ORLOV's {what}, {Q}.",
        f"{ON} the message {Q} was sent to {REYES} from ORLOV's {what} by DIAZ.",
    ):
        for writer in ("diaz", "reyes", "orlov"):
            for who in ((DIAZ, REYES), ("ORLOV", REYES)):
                got = audit(_diaz_wrote_reyes(writer), text, who=who)[0]
                assert got is Verdict.UNPROVEN, (text, writer, who)
    text = f"{ON} DIAZ sent {REYES} {Q} from DIAZ's {what}."
    assert audit(_diaz_wrote_reyes(), text, who=(DIAZ, REYES))[0] is not Verdict.CONTRADICTED
    got = audit(_diaz_wrote_reyes("orlov"), text, who=(DIAZ, REYES))[0]
    assert got is Verdict.CONTRADICTED


@pytest.mark.parametrize(
    "text",
    [
        f"The message {Q} was not sent by DIAZ.",
        f"{Q} was never sent by DIAZ.",
        f"{ON} there was no message from DIAZ to {REYES} saying {Q}.",
        f"{ON} DIAZ sent {REYES} no message saying {Q}.",
        f"DIAZ told agents he did not write {Q}.",
        f"The message {Q}, which DIAZ sent to agents, came from his supplier.",
        f"The message {Q}, which DIAZ wrote back to, came from his supplier.",
        f"DIAZ sent his lawyer the message {Q}, which he had received.",
        f'DIAZ\'s reply to {Q} was "ok."',
        f'DIAZ\'s answer to the question {Q} was "ok."',
        f"DIAZ's incoming message read {Q}.",
        f"DIAZ's question about the message {Q} went unanswered.",
        f"{Q} was sent by the man DIAZ called.",
        f"{Q} was sent by a person DIAZ knew.",
    ],
)
def test_denied_or_received_words_have_no_writer(text: str):
    for writer in ("diaz", "reyes", "orlov"):
        for who in ((DIAZ,), (DIAZ, REYES)):
            got = audit(case(DAY, None, writer=writer), text, who=who)[0]
            assert got is Verdict.UNPROVEN, (text, writer, who)


@pytest.mark.parametrize(
    "text",
    [
        f"{ON} a message from DIAZ said {Q}.",
        f"{ON} a Signal message from DIAZ stated: {Q}.",
        f"{ON} {REYES} received a message from DIAZ that stated {Q}.",
        f"{ON} DIAZ (+12125552220) wrote {REYES}, {Q}.",
        f"{ON} DIAZ ((212) 555-2220) wrote {REYES}, {Q}.",
        f"{ON} {REYES} received {Q} from DIAZ at {OWN}.",
        f"{ON} {REYES} received a message from DIAZ at {OWN} saying {Q}.",
        f"{ON} DIAZ's phone sent {REYES} {Q}.",
        f"{ON} DIAZ's number, {OWN}, sent {REYES} {Q}.",
        f"The message {Q} was sent from DIAZ's phone.",
        f'DIAZ, a/k/a "Tito," wrote {Q}.',
        f"Target Subject DIAZ wrote {Q}.",
    ],
)
def test_common_wordings_are_still_tested(text: str):
    got = audit(_diaz_wrote_reyes("orlov"), text, who=(DIAZ, REYES))[0]
    assert got is Verdict.CONTRADICTED
    assert audit(_diaz_wrote_reyes(), text, who=(DIAZ, REYES))[0] is not Verdict.CONTRADICTED


def test_a_later_clause_denies_nothing_about_the_quote():
    assert _writers(f"{ON} DIAZ wrote {REYES}, {Q}, and ORLOV never replied.") == {DIAZ}


INNER = f"'{QUOTE}'"


@pytest.mark.parametrize("writer", ["reyes", "diaz", "orlov"])
@pytest.mark.parametrize("row", [BOTH, BOTH[::-1]])
@pytest.mark.parametrize(
    "text",
    [
        f"{ON} {REYES} wrote, 'DIAZ said {Q}'.",
        f'{ON} {REYES} wrote, "DIAZ said {INNER}".',
        f"{ON} {REYES} wrote, “DIAZ said ‘{QUOTE}’”.",
        f"{ON} {REYES} wrote, “DIAZ said “{QUOTE}””.",
        f"{ON} {REYES} wrote, 'DIAZ said {Q} and left'.",
        f"{ON} {REYES} wrote DIAZ, 'he said {Q}'.",
        f"{ON} {REYES} received from DIAZ the message 'he said {Q}'.",
        f'{ON} DIAZ texted {REYES} on Signal, "you said {INNER}".',
        f'DIAZ wrote "{QUOTE} later". Someone wrote {Q}.',
        f'Someone wrote {Q}. DIAZ wrote "{QUOTE} later".',
        f"DIAZ wrote '{QUOTE} later'. Someone wrote '{QUOTE}'.",
        f"DIAZ wrote {Q}. Someone wrote {Q}.",
        f"DIAZ wrote {Q}, and then someone wrote {Q}.",
        f'{ON} DIAZ wrote {REYES}, "{QUOTE} later".',
        f"{ON} DIAZ wrote {REYES}, {Q}, and then 'ORLOV said {Q}'.",
        f'{ON} DIAZ wrote {REYES}, "ORLOV said {QUOTE}".',
    ],
)
def test_words_in_a_second_quote_are_not_the_first_writers(text, row, writer):
    """The bots' reviews of #404: the row on the outer quote's writer, or on the writer of the
    other quote, stood and somebody else's message contradicted it."""
    conn = case(DAY, None, writer=writer)
    assert audit(conn, text, who=row, time_names=BOTH)[0] is Verdict.UNPROVEN


def test_a_quote_that_holds_another_is_still_its_writers():
    words = f"you said {INNER} twice"
    conn = _diaz_wrote_reyes()
    conn.execute("UPDATE messages SET body = ?", (words,))
    text = f'{ON} DIAZ texted {REYES}, "{words}".'
    filler = LocalAssumptionFiller(
        FakeModel("{}"), conn, template="{claim} {paragraph} {templates} {channels}"
    )
    said = filler.stated_sender(claim(text, ClaimType.COMMUNICATION), words)
    assert said == "person:diaz"


def test_a_word_within_another_quotes_word_is_not_the_quote_again():
    conn = _diaz_wrote_reyes()
    conn.execute("UPDATE messages SET body = 'ok'")
    text = f'{ON} DIAZ wrote {REYES}, "ok". ORLOV wrote, "look here".'
    row = "{claim} {paragraph} {templates} {channels}"
    filler = LocalAssumptionFiller(FakeModel("{}"), conn, template=row)
    said = claim(text, ClaimType.COMMUNICATION)
    assert filler.stated_sender(said, "ok") == "person:diaz"
    text = text.replace("look here", "ok then")
    assert filler.stated_sender(claim(text, ClaimType.COMMUNICATION), "ok") is None

"""Who said the quoted words: a name right after an act ("DIAZ sent REYES a message, (quote)") is
the one it was done to, so a sender row that names REYES is refused, whatever the message shows
(`only_addressed`, core/audit/assumption_filler.py). Synthetic; no model."""

from __future__ import annotations

import pytest

from core.audit import plain_sentence
from core.audit.assumption_filler import only_addressed
from core.contracts import Verdict
from tests.test_told_or_typed import DAY, QUOTE, audit, case

Q = f'"{QUOTE}"'
REYES = "Marcus Reyes"
ON = "On June 2, 2026,"


def _to(text: str, name: str = REYES) -> bool:
    return only_addressed(name, text, QUOTE)


@pytest.mark.parametrize("act", sorted(plain_sentence.DONE_TO))
def test_every_act_the_grammar_lists_was_done_to_the_name_after_it(act: str):
    for between in ("", "back ", "then "):
        assert _to(f"{ON} DIAZ {act} {between}{REYES}, {Q}.")
    assert _to(f"{ON} DIAZ then {act} {REYES} a Signal message reading {Q}.")
    assert _to(f"{ON} DIAZ {act} ORLOV and {REYES}, {Q}.")
    assert _to(f'{ON} DIAZ {act} the Signal user "Kay R" a message, {Q}.', "Kay R")
    assert _to(f"{ON} DIAZ {act} (212) 555-0199, {Q}.", "(212) 555-0199")
    assert not _to(f"{ON} {REYES} {act} DIAZ, {Q}.")


def test_the_acts_hold_the_plain_words_for_saying():
    assert {"sent", "asked", "answered", "wrote", "replied", "told", "contacted", "called"} <= set(
        plain_sentence.DONE_TO
    )


@pytest.mark.parametrize(
    "text",
    [
        f"{Q}, asked {REYES} on June 2, 2026.",
        f"{ON} {Q}, then wrote {REYES}.",
        f"{ON} DIAZ said {REYES} wrote {Q}.",
        f"{ON} when DIAZ asked {REYES} had replied {Q}.",
        f"{ON} DIAZ asked {REYES}, who replied {Q}.",
        f"{ON} DIAZ answered {REYES}'s {Q} message.",
        f"{ON} DIAZ received {REYES}, {Q}.",
    ],
)
def test_a_name_after_an_act_may_still_be_the_writer(text: str):
    assert not _to(text)


def test_a_message_to_somebodys_phone_is_not_that_persons():
    assert _to(f"{ON} DIAZ sent {REYES}'s phone a message, {Q}.")
    assert _to(f"{ON} DIAZ sent {REYES}'s second phone a message, {Q}.")


@pytest.mark.parametrize("act", ["asked", "answered", "wrote", "replied to", "contacted", "sent"])
def test_ones_own_message_never_supports_a_claim_that_the_other_said_it(act: str):
    conn = case(DAY, None)  # typed by REYES, to DIAZ
    for a, b in ((REYES, "DIAZ"), ("DIAZ", REYES)):
        for text in (f"{ON} {a} {act} {b}, {Q}.", f"{a} {act} {b}, {Q}, on June 2, 2026."):
            for sender in ((REYES, "DIAZ"), ("DIAZ", REYES)):  # whom the model's sender row names
                got = audit(conn, text, who=sender, time_names=(REYES, "DIAZ"))[0]
                if a == REYES:  # the claim is right
                    assert got is not Verdict.CONTRADICTED
                    # a reply is the expert's where nothing came before it (filler 45)
                    left = ("answered", "contacted", "replied to")
                    assert got is Verdict.SUPPORTED or act in left
                else:
                    assert got is not Verdict.SUPPORTED


@pytest.mark.parametrize("what", ["a message,", "a Signal message reading", "the message"])
def test_sent_somebody_a_message(what: str):
    conn = case(DAY, None)
    both = (REYES, "DIAZ")
    for sender in (both, both[::-1]):
        wrong = f"{ON} DIAZ sent {REYES} {what} {Q}."
        assert audit(conn, wrong, who=sender, time_names=both)[0] is not Verdict.SUPPORTED
        right = f"{ON} {REYES} sent DIAZ {what} {Q}."
        got = audit(conn, right, who=sender, time_names=both)[0]
        assert got is Verdict.SUPPORTED  # a refused sender row is filled from the claim's words


@pytest.mark.parametrize(
    "form",
    [
        "{b} was sent {q} by {a}.",
        "{b} was sent {q} by {a} on Signal.",
        "{b} was sent a message by {a}, {q}.",
        "{b} was sent this message by {a}: {q}.",
        "{b} was asked by {a}, {q}.",
        "{b} was then told {q} by {a}.",
        "{b} received {q} from {a} on Signal.",
        "{b} received a message from {a}, {q}.",
        "{b} got a Signal message from {a}, {q}.",
    ],
)
def test_the_one_an_act_was_done_to_is_not_its_writer(form: str):
    both = (REYES, "DIAZ")
    for a, b in (both, both[::-1]):
        text = f"{ON} {form.format(a=a, b=b, q=Q)}"
        assert _to(text, b) and not _to(text, a)
        for sender in (both, both[::-1]):
            got = audit(case(DAY, None), text, who=sender, time_names=both)[0]  # typed by REYES
            assert got is not (Verdict.CONTRADICTED if a == REYES else Verdict.SUPPORTED)


@pytest.mark.parametrize(
    "text",
    [
        f"{ON} {REYES} was asked by DIAZ and wrote {Q}.",
        f"{ON} {REYES} received a message from DIAZ and replied {Q}.",
        f"{ON} {REYES} was said to have a Signal message, {Q}.",
        f"{ON} DIAZ was sent a message by {REYES}, {Q}.",
        f"{ON} a Signal message to the phone from {REYES} read {Q}.",
        f"{ON} DIAZ said {REYES} stated {Q}.",
    ],
)
def test_the_writer_beside_a_passive_or_a_second_act(text: str):
    assert not _to(text)

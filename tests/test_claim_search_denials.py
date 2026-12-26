"""A denial, an only or a first beside the very record it speaks against is never shown.

SYNTHETIC. core/audit/claim_denials.py refuses every such word of the claim's own unless a search
or the cited records carry it."""

from __future__ import annotations

import pytest

from core.audit.record_search import RecordSearch
from tests.test_claim_search_checks import NOOR, Phone, part, used

TEXT = "the car is here"

DENIED = (
    # what got through before, with a text from QUILL to NOOR cited for each
    "QUILL did not text NOOR.",
    "On March 4, 2026, QUILL didn't text NOOR.",
    "At 10:00 a.m. on March 4, 2026, QUILL did not text NOOR.",
    "They weren't sent by QUILL.",
    "QUILL would not text NOOR.",
    "QUILL refused to text NOOR.",
    "QUILL's text to NOOR was not delivered.",
    "QUILL made no mention of the car.",
    "QUILL did not mention the car.",
    "QUILL was not the sender.",
    # passives, and others of the kind
    "The message was not sent by QUILL.",
    "The car was never mentioned.",
    "NOOR was not told about the car.",
    "Nothing was said of the car.",
    "Nobody texted NOOR.",
    "QUILL failed to text NOOR.",
    "QUILL declined to text NOOR.",
    "QUILL decided against texting NOOR.",
    "QUILL avoided texting NOOR.",
    "QUILL never told NOOR that the car was there.",
    "QUILL texted NOOR, but not about the car.",
    "QUILL texted NOOR that the car was there and did not text again.",
    "It is clear that QUILL did not text NOOR.",
    "The records confirm that QUILL did not text NOOR.",
    "QUILL called because NOOR had not texted.",
    "The message had no text.",
)
MORE = (
    "Only QUILL texted NOOR.",
    "QUILL alone texted NOOR.",
    "QUILL texted NOOR first.",
    "QUILL was the first to text NOOR.",
    "The car was the last thing QUILL texted about.",
    "It was always about the car.",
)


def phone() -> tuple[Phone, tuple[str, str]]:
    p = Phone()
    return p, (p.message("03-04 10:00", TEXT, out=True), TEXT)


@pytest.mark.parametrize("claim", DENIED + MORE)
def test_a_denial_beside_the_record_it_denies_is_refused(claim):
    p, m = phone()
    assert p.refused(claim, part(claim, "shown", m))
    assert p.refused(claim, part(claim, "open", m)) == ""


@pytest.mark.parametrize("claim", [c for c in DENIED if " not " in c or "n't " in c])
def test_a_denial_cut_off_from_what_it_denies_is_refused(claim):
    p, m = phone()
    at = claim.index(" not ") + 4 if " not " in claim else claim.index("n't ") + 3
    cut = [part(claim[:at], "shown", m), part(claim[at + 1 :], "shown", m)]
    assert p.refused(claim, *cut)


def test_a_denial_passes_when_a_search_of_the_period_finds_nothing():
    p, _ = phone()
    p.message("03-20 12:00", "hi")
    claim = "From March 6 through March 9, 2026, QUILL did not write to NOOR by SMS."
    days = {"after": "2026-03-06", "before": "2026-03-09"}
    none = used(p, "messages", **{"to": NOOR, "app": "SMS", **days})
    assert RecordSearch(p.conn).run("messages", none["filters"]).total == 0
    assert p.refused(claim, part(claim, "shown", searches=[none])) == ""
    assert p.refused(claim, part(claim, "shown"))


def test_a_denial_inside_what_a_message_says_is_the_messages():
    p = Phone()
    m = p.message("03-04 10:00", "i havent opened it, only looked")
    for claim in (
        "NOOR said she had not opened it.",
        "NOOR told QUILL that she had not opened it.",
        "NOOR replied that she had never opened it, only looked.",
    ):
        assert p.refused(claim, part(claim, "shown", (m, "i havent opened it"))) == "", claim


def test_a_message_said_to_say_no_must_say_no_to_something():
    p, m = phone()
    claim = "QUILL told NOOR that the car was not there."
    assert p.refused(claim, part(claim, "shown", m))


def test_a_picture_with_no_text_is_read_off_the_record():
    p = Phone()
    empty, full = p.message("03-04 10:00", "", out=True), p.message("03-04 10:05", TEXT, out=True)
    claim = "QUILL sent NOOR a message with no text."
    assert "'no' is the claim's own word" not in p.refused(claim, part(claim, "shown", empty))
    assert p.refused(claim, part(claim, "shown", (full, TEXT)))


def test_the_first_and_the_last_of_those_just_told_of():
    p = Phone()
    a, b = p.call("03-04 10:00", 60), p.call("03-04 10:30", 41)
    claim = (
        "QUILL called NOOR twice on March 4, 2026. The first came at 10:00 a.m., and the last at"
        " 10:30 a.m. lasted only 41 seconds."
    )
    words = (
        "QUILL called NOOR twice on March 4, 2026.",
        "The first came at 10:00 a.m., ",
        "and the last at 10:30 a.m. lasted only 41 seconds.",
    )
    day = used(p, "calls", **{"to": NOOR, "after": "2026-03-04", "before": "2026-03-04"})
    twice = part(words[0], "shown", a, b, searches=[day])
    right = p.refused(claim, twice, part(words[1], "shown", a), part(words[2], "shown", b))
    assert right == ""
    assert p.refused(claim, twice, part(words[1], "shown", b), part(words[2], "shown", a))


@pytest.mark.parametrize(
    "claim",
    ["QUILL texted NOOR no later than 10:00 a.m. on March 4, 2026.", "QUILL not only texted NOOR."],
)
def test_a_not_that_denies_nothing(claim):
    p, m = phone()
    assert "claim's own word" not in p.refused(claim, part(claim, "shown", m))

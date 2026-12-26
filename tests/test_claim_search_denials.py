"""A denial, an only or a first beside the very record it speaks against is never shown.

SYNTHETIC. core/audit/claim_denials.py refuses every such word of the claim's own unless a search
or the cited records carry it."""

from __future__ import annotations

import pytest

from core.audit.record_search import RecordSearch
from tests.test_claim_search_checks import NOOR, OTTO, Phone, part, used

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


@pytest.mark.parametrize(
    ("claim", "text"),
    [
        # the message is said to hold the word, and holds another
        ("QUILL told NOOR that only the back door was open.", "back door open. front one too"),
        ("QUILL told NOOR that he alone knew.", "only u and otto know"),
        ("QUILL wrote that it was the first of the lamps.", "it is one of the lamps"),
        # it says no, to something else
        ("QUILL told NOOR that he could not come after 6.", "i cant come before 6"),
        ("QUILL wrote NOOR that he was not refusing a refund.", "im not giving a refund"),
        ("QUILL replied that he did not have it and made no other offer.", "i dont have it"),
        ("QUILL told NOOR that his account remained unpaid.", "ur all paid up"),
        ("QUILL wrote back that it had been left unopened.", "i already opened it"),
        ("The price of 200 was rejected by QUILL in a text to NOOR.", "200 is ok"),
        ("QUILL wrote NOOR that he had been paid nothing.", "he paid 40 not 60"),
        ("QUILL wrote NOOR about the car, which he denied.", "yes but i didnt touch it"),
        ("QUILL answered NOOR in the negative.", "yes"),
        ("QUILL told NOOR that he had yet to renew it.", "already renewed it"),
        ("QUILL told NOOR that the code had not been changed.", "no they changed the code"),
        ("QUILL insisted to NOOR on cash only.", "zelle only no cash"),
        ("QUILL replied to NOOR that nobody had.", "no. he did"),
        ("QUILL told NOOR that Otto had not called him.", "otto called me. i didnt pick up"),
        ("QUILL denied to NOOR that he had taken the car.", "i took the car, not the van"),
        ("QUILL denied it to NOOR.", "not today"),
        ("QUILL wrote NOOR that he was by himself.", "me and otto, not alone here ok"),
        ("QUILL wrote NOOR that the car was not only his.", "its only mine"),
        ("QUILL told NOOR that he was not coming.", "im coming if i can"),
        # the claim's own words again, after the comma
        ("When QUILL wrote NOOR that the car was here, nobody answered.", TEXT),
        ("When QUILL asked who took the jack, nobody said that they had it.", "who took the jack"),
        ("QUILL, who wrote that the car was here, never called.", TEXT),
        ("Writing NOOR that the car was here, QUILL did not name a price.", TEXT),
    ],
)
def test_the_word_must_be_the_messages_own(claim, text):
    p = Phone()
    m = p.message("03-04 10:00", text, out=True)
    assert p.refused(claim, part(claim, "shown", (m, text)))


@pytest.mark.parametrize(
    ("claim", "text"),
    [
        ("QUILL told NOOR that only the back door was open.", "only the back door is open"),
        ("QUILL told NOOR that it was the first lamp.", "its the first lamp"),
        ("QUILL wrote NOOR that nobody had told him.", "nobody told me"),
        ("QUILL answered NOOR in the negative.", "nah"),
        ("QUILL denied to NOOR that he had taken the car.", "i didnt take the car"),
        ("QUILL wrote NOOR that the car was not only his.", "its not only mine"),
        ("QUILL wrote NOOR that it was not his.", "not mine"),
        ("'No you didnt,' QUILL wrote to NOOR.", "no you didnt"),
        ("QUILL told NOOR that he owed no more than 500.", "i owe 500 at most"),
    ],
)
def test_the_word_that_the_message_has_passes(claim, text):
    p = Phone()
    m = p.message("03-04 10:00", text, out=True)
    assert p.refused(claim, part(claim, "shown", (m, text))) == ""


@pytest.mark.parametrize(
    ("claim", "text"),
    [
        ("NOOR's message made no mention of a price.", "bring the lamp"),
        ("NOOR wrote that she was waiting and gave no date.", "still waiting"),
        ("NOOR answered QUILL without message content of any other kind.", "ok"),
        ("NOOR declined, writing that she was not doing that.", "i am not doing that"),
        ("NOOR wrote QUILL to use the back door in order to avoid notice.", "use the back door"),
    ],
)
def test_the_price_right_ones_that_stay_open(claim, text):
    """True, and turned away: code cannot tell these from the same words beside a record that
    speaks against them. The examiner reads them."""
    p = Phone()
    m = p.message("03-04 10:00", text)
    assert p.refused(claim, part(claim, "shown", (m, text)))


def test_none_of_the_calls_was_answered():
    p = Phone()
    a, b = p.call("03-04 09:20", 0, way="missed"), p.call("03-04 09:24", 0, way="missed")
    c = p.call("03-04 09:31", 125, way="incoming")
    head = "NOOR called QUILL three times on March 4, 2026, at 9:20, 9:24 and 9:31 a.m., "
    for tail in ("and none of the three calls was answered.", "and none of them was answered."):
        parts = (part(head, "shown", a, b, c), part(tail, "shown", a, b))
        assert "'none'" in p.refused(head + tail, *parts), tail
    head = "NOOR called QUILL on March 4, 2026, at 9:20 and 9:24 a.m., "
    for tail in (
        "and neither of those calls went unanswered.",
        "and none of the two calls went unanswered.",
    ):
        parts = (part(head, "shown", a, b), part(tail, "shown", a, b))
        assert p.refused(head + tail, *parts)
    tail = "and neither of those calls was answered."
    parts = (part(head, "shown", a, b), part(tail, "shown", a, b))
    assert p.refused(head + tail, *parts) == ""


def test_the_first_of_two_to_do_something_is_no_order_of_cited_records():
    p = Phone()
    p.message("03-04 10:00", "60")
    m = p.message("03-04 10:02", "last time it was 50", out=True)
    claim = "On March 4, 2026, QUILL was the first of the two to name a price."
    assert p.refused(claim, part(claim, "shown", m))
    b = p.call("03-04 14:05", 60)
    claim = "Of the calls between QUILL and NOOR on March 4, 2026, the earliest was QUILL's."
    assert p.refused(claim, part(claim, "shown", b))


@pytest.mark.parametrize("who", ["NOOR alone called QUILL{}.", "Only NOOR called QUILL{}."])
def test_a_search_of_one_persons_calls_shows_no_only(who):
    p = Phone()
    p.call("02-20 09:00", way="incoming")
    a = p.call("03-04 10:00", way="incoming")
    p.call("03-20 09:00", way="incoming")
    claim = who.format(" from March 2 through March 8, 2026, by the call log")
    days = {"app": "Phone", "after": "2026-03-02", "before": "2026-03-08"}
    hers, all_ = used(p, "calls", **{"from": NOOR}, **days), used(p, "calls", **days)
    assert p.refused(claim, part(claim, "shown", a, searches=[hers]))
    p.call("03-05 10:00", way="incoming", far=OTTO)
    assert p.refused(claim, part(claim, "shown", a, searches=[hers]))
    assert p.refused(claim, part(claim, "shown", a, searches=[all_ | {"found": 2}]))


def test_what_was_answered_counts_and_not_what_was_asked():
    p = Phone()
    a = p.message("03-04 10:00", "u never sent the price")
    b = p.message("03-04 10:05", "i sent it fri", out=True)
    claim = "QUILL replied to NOOR that he had never sent it."
    cited = (a, "u never sent the price"), (b, "i sent it fri")
    assert p.refused(claim, part(claim, "shown", *cited))
    c = p.message("03-04 10:10", "did u tell otto")
    d = p.message("03-04 10:12", "no", out=True)
    claim = "QUILL replied to NOOR that he had not told him."
    assert p.refused(claim, part(claim, "shown", (c, "did u tell otto"), (d, "no"))) == ""


def test_an_exchange_that_opened_with_a_message_and_a_single_call():
    p = Phone()
    p.message("03-04 09:00", "", out=True)
    m = p.message("03-04 09:06", "que es eso")
    claim = 'The exchange between QUILL and NOOR on March 4, 2026 opened with her "que es eso."'
    assert p.refused(claim, part(claim, "shown", (m, "que es eso")))
    p.call("03-04 12:00", 5)
    c = p.call("03-04 12:02", 95)
    claim = "Records for March 4, 2026 reflect a single outgoing call from QUILL to NOOR."
    assert p.refused(claim, part(claim, "shown", c))

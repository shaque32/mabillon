"""A count is of every record its own words fit: a search kept to one way, phone, person, app,
length, day or word that the claim does not name finds fewer, and proves no such count. Synthetic
case01 only; nothing here asks a model."""

from __future__ import annotations

import pytest

from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from eval import run_pipeline as rp
from tests.test_claim_search_checks import part, used
from tests.test_claim_search_wrong_details import _phone

ONE = {"phone": "item1"}
MARCH = {"after": "2026-03-01 00:00", "before": "2026-03-31 00:00"}
HALF = {"after": "2026-03-01 00:00", "before": "2026-03-16 00:00"}
SEIZED = "The phone was seized on June 1, 2025."
PERIOD = "From March 1, 2026 through March 30, 2026, agents reviewed the calls on Item 1."


@pytest.fixture(scope="module")
def says(tmp_path_factory):  # noqa: ANN001, ANN201
    conn = rp.build_case("case01", tmp_path_factory.mktemp("narrow") / "case01.db")

    def of(claim: str, kind: str, filters: dict, document: str | None = None, finding="shown",
           cited: int = 0, n: int | None = None) -> str:  # fmt: skip
        """What is said against a claim whose {n} is what the search finds; "" when it passes."""
        check = AnswerCheck(conn)
        found = check.search.run(kind, filters)
        assert found.total
        claim = claim.format(n=f"{found.total if n is None else n:,}")
        one = {
            "words": claim, "finding": finding, "confirm": None, "why": "See the search.",
            "records": [{"id": i, "quote": ""} for i in sorted(found.ids)[:cited]],
            "searches": [{"search": kind, "filters": filters, "found": found.total}],
        }  # fmt: skip
        check.who.document = document
        return " / ".join(check.problems(claim, ClaimAnswer.model_validate({"parts": [one]})))

    of.found = lambda kind, filters: AnswerCheck(conn).search.run(kind, filters).total
    yield of
    conn.close()


CALLS = [
    "There were {n} calls on Item 1.",
    "Item 1 recorded {n} calls.",
    "The user of Item 1 had {n} calls.",
    "The number of calls on Item 1 was {n}.",
    "There are {n} calls in the call log of Item 1.",
    "Item 1 holds {n} calls that agents extracted.",
    "The target phone made or received {n} calls.",
    "PETROV had {n} calls on Item 1.",
]
MESSAGES = [
    "There were {n} messages on Item 1.",
    "The user of Item 1 had {n} messages.",
    "Item 1 contains {n} messages.",
    "The number of messages on Item 1 was {n}.",
]


@pytest.mark.parametrize("document", [None, SEIZED])
@pytest.mark.parametrize("claim", CALLS)
def test_a_narrower_search_proves_no_count_of_calls(says, claim: str, document: str | None):
    assert says(claim, "calls", ONE, document) == ""  # all 18 of them
    for less in (
        {"direction": "incoming"}, {"direction": "outgoing"}, {"from": "PETROV"},
        {"with": "+12125550133"}, {"max_seconds": "30"}, {"min_seconds": "60"}, MARCH,
        {"direction": "incoming", **MARCH},
    ):  # fmt: skip
        assert "fit that" in says(claim, "calls", {**ONE, **less}, document), less


@pytest.mark.parametrize("document", [None, SEIZED])
@pytest.mark.parametrize("claim", MESSAGES)
def test_a_narrower_search_proves_no_count_of_messages(says, claim: str, document: str | None):
    assert says(claim, "messages", ONE, document) == ""
    for less in (
        {"direction": "incoming"}, {"from": "PETROV"}, {"app": "Telegram"}, {"text": "need"}, MARCH,
    ):  # fmt: skip
        assert "fit that" in says(claim, "messages", {**ONE, **less}, document), less


@pytest.mark.parametrize("kind", ["calls", "messages"])
@pytest.mark.parametrize("where", ["", " across both phones"])
def test_one_phone_is_not_every_phone(says, kind: str, where: str):
    claim = f"There were {{n}} {kind}{where}."
    assert says(claim, kind, {}) == ""
    assert "fit that" in says(claim, kind, ONE)


@pytest.mark.parametrize(("claim", "kind", "filters"), [
    ("There were {n} incoming calls on Item 1.", "calls", {"direction": "incoming"}),
    ("Item 1 recorded {n} incoming messages.", "messages", {"direction": "incoming"}),
    ("There were {n} calls from PETROV on Item 1.", "calls", {"from": "PETROV"}),
    ("Item 1 made {n} calls.", "calls", {"direction": "outgoing"}),
    ("There were {n} Telegram messages on Item 1.", "messages", {"app": "Telegram"}),
    ("There were {n} calls on Item 1 between March 1, 2026 and March 30, 2026.", "calls", MARCH),
    ("The phone logged {n} calls.", "calls", {}),
])  # fmt: skip
def test_a_limit_the_claim_names_may_narrow_its_search(says, claim, kind, filters):  # noqa: ANN001
    for document in (None, SEIZED):
        assert says(claim, kind, {**ONE, **filters}, document) == ""


def test_a_count_takes_its_days_from_no_other_sentence(says):
    lot = 'Agents watched the lot from March 1, 2026 through March 30, 2026 (the "SURVEILLANCE").'
    for claim in (
        "There were {n} calls on Item 1.", "Item 1 recorded {n} calls.",
        "There were {n} calls on Item 1 during that period.",
        "During the SURVEILLANCE, Item 1 recorded {n} calls.",
        "During the SURVEILLANCE and after it, Item 1 recorded {n} calls.",
        "That March, Item 1 had {n} calls.",
    ):  # fmt: skip
        for document in (None, SEIZED, PERIOD, lot):
            for less in (MARCH, {"direction": "incoming", **MARCH}, HALF):
                assert says(claim, "calls", {**ONE, **less}, document), (claim, less)


# each names a way, a length, a person, an app or a time and keeps the count to none
WIDER = [
    "There were {n} calls on Item 1, short or long.",
    "There were {n} calls on Item 1 of any length.",
    "Item 1 had {n} calls whatever their length.",
    "Item 1 made or received {n} calls.",
    "Item 1 placed or took {n} calls.",
    "There were {n} incoming and outgoing calls on Item 1.",
    "There were {n} incoming or outgoing calls on Item 1.",
    "There were {n} calls on Item 1 in both directions.",
    "There were {n} calls to and from Item 1.",
    "There were {n} calls on Item 1, some of them incoming.",
    "There were {n} calls on Item 1, some from PETROV.",
    "There were {n} calls on Item 1, PETROV's among them.",
    "There were {n} calls on Item 1, as agents said.",
    "There were {n} calls involving Item 1.",
    "The {n} calls on Item 1 are all there are.",
]
WIDER_MESSAGES = [
    "There were {n} messages on Item 1, Telegram included.",
    "There were {n} messages on Item 1, some on Telegram.",
    "There were {n} messages on Item 1, in Telegram and elsewhere.",
    "There were {n} messages on Item 1 in every app.",
    "Item 1 had {n} incoming and outgoing messages.",
    "Item 1 sent and received {n} messages.",
    "There were {n} messages on Item 1, many from PETROV.",
]
LESS = (
    {"direction": "incoming"}, {"direction": "outgoing"}, {"from": "PETROV"},
    {"max_seconds": "30"}, {"min_seconds": "60"}, MARCH, HALF,
)  # fmt: skip


@pytest.mark.parametrize("claim", WIDER)
def test_words_that_take_in_every_call_limit_none(says, claim: str):
    assert says(claim, "calls", ONE) == ""
    for document in (None, SEIZED, PERIOD):
        for less in LESS:
            assert says(claim, "calls", {**ONE, **less}, document), less


@pytest.mark.parametrize("claim", WIDER_MESSAGES)
def test_words_that_take_in_every_message_limit_none(says, claim: str):
    assert says(claim, "messages", ONE) == ""
    for less in ({"direction": "incoming"}, {"from": "PETROV"}, {"app": "Telegram"}, MARCH):
        assert says(claim, "messages", {**ONE, **less}), less


def test_an_app_or_person_named_beside_others_limits_none(says):
    """Read as a limit by nobody; the right count of these two is left open too."""
    for claim, less in (
        ("There were {n} messages on Item 1 on Telegram and other apps.", {"app": "Telegram"}),
        ("There were {n} messages on Item 1, from PETROV and others.", {"from": "PETROV"}),
    ):
        assert says(claim, "messages", {**ONE, **less})


@pytest.mark.parametrize("claim", [
    "There were {n} calls on Item 1 recently.",
    "There were {n} calls on Item 1 so far.",
    "There were {n} calls on Item 1 before the arrest.",
    "There were {n} calls on Item 1 during the investigation.",
    "There were {n} calls on Item 1 at the relevant time.",
    "There were {n} calls on Item 1 in the days before March 30, 2026.",
    "There were {n} calls on Item 1 shortly after March 1, 2026.",
    "From March 1, 2026 through March 30, 2026 and later, Item 1 had {n} calls.",
    "There were {n} successful calls on Item 1.",
    "{n} was the number of calls on Item 1.",
    "There were as many as {n} calls on Item 1.",
    "Item 1's calls numbered {n}.",
    "Agents noted there were {n} calls on Item 1.",
])  # fmt: skip
def test_a_count_whose_words_code_cannot_read_is_open(says, claim: str):
    for document in (None, SEIZED, PERIOD):
        for less in LESS:
            assert says(claim, "calls", {**ONE, **less}, document), less


@pytest.mark.parametrize(("claim", "right"), [
    ("There were {n} calls on Item 1 during the month of March 2026.", MARCH),
    ("There were {n} calls on Item 1 in March 2026.", MARCH),
    ("There were {n} calls on Item 1 between March 1, 2026 and March 30, 2026.", MARCH),
    ("There were {n} calls on Item 1 since March 1, 2026.", {"after": "2026-03-01 00:00"}),
])  # fmt: skip
def test_a_period_in_the_claims_own_words_is_counted_whole(says, claim: str, right: dict):
    assert says(claim, "calls", {**ONE, **right}) == ""
    assert says(claim, "calls", {**ONE, **HALF})


def _over(first: int, last: int) -> dict:
    return {**ONE, "after": f"2026-03-{first:02} 00:00", "before": f"2026-03-{last + 1:02} 00:00"}


@pytest.mark.parametrize("kind", ["calls", "messages"])
@pytest.mark.parametrize("claim", [
    "From March {a}, 2026 through March {b}, 2026, Item 1 had {{n}} {k}.",
    "There were {{n}} {k} on Item 1 between March {a}, 2026 and March {b}, 2026.",
    "Item 1 recorded {{n}} {k} from March {a} to March {b}, 2026.",
])  # fmt: skip
def test_every_period_by_the_search_of_every_other(says, claim: str, kind: str):
    """Crossed: what a search of some days finds bears out a count over those days and, wherever
    the other days hold another number, over no others."""
    days = [(1, 10), (1, 15), (1, 30), (5, 15), (8, 30), (15, 30)]
    found = {d: says.found(kind, _over(*d)) for d in days}
    assert len(set(found.values())) > 3
    for a, b in days:
        said = claim.format(a=a, b=b, k=kind)
        assert says(said, kind, _over(a, b)) == "", said
        for other in days:
            if found[other] != found[a, b]:
                assert says(said, kind, _over(*other)), (said, other)


def test_a_narrower_search_makes_no_right_count_differ(says):
    claim = "There were {n} calls on Item 1."
    for less in ({"direction": "incoming"}, {"from": "PETROV"}, MARCH):
        why = says(claim, "calls", {**ONE, **less}, finding="differs", cited=3, n=18)
        assert "holds '18 calls' as the claim counts it" in why
    assert says(claim, "calls", ONE, finding="differs", cited=3, n=12) == ""


@pytest.mark.parametrize("n", ["1500", "2500", "1032", "10310"])
def test_a_number_with_no_comma_is_a_count_too(says, n: str):
    for claim in (f"There were {n} messages on Item 1.", f"Item 1 holds {n} messages."):
        assert f"'{n} messages'" in says(claim, "messages", ONE)
    assert says("There were 1031 messages on Item 1.", "messages", ONE) == ""


ALL_OF_THEM = [
    "Item 1 logged {n} calls (PETROV's included).",
    "Item 1 had {n} calls (short ones included).",
    "Item 1 had {n} calls lasting any length of time.",
    "Item 1 had {n} calls, incoming and outgoing alike.",
    "Item 1 had {n} calls across all apps.",
]


@pytest.mark.parametrize("claim", ALL_OF_THEM)
def test_a_word_that_takes_in_all_calls_limits_none(says, claim: str):
    assert says(claim, "calls", ONE) == ""
    for less in ({"direction": "incoming"}, {"direction": "outgoing"}, {"from": "PETROV"},
                 {"max_seconds": "30"}, {"min_seconds": "30"}, HALF):  # fmt: skip
        assert says(claim, "calls", {**ONE, **less}), less


@pytest.mark.parametrize("claim", [
    "Item 1 had {n} messages (Telegram included).",
    "Item 1 had {n} messages across all apps.",
    "Item 1 had {n} messages on all topics.",
    "Item 1 had {n} messages, incoming and outgoing alike.",
])  # fmt: skip
def test_a_word_that_takes_in_all_messages_limits_none(says, claim: str):
    assert says(claim, "messages", ONE) == ""
    for less in ({"app": "Telegram"}, {"text": "need"}, {"direction": "incoming"}):
        assert says(claim, "messages", {**ONE, **less}), less


@pytest.mark.parametrize("when", [
    "in early March 2026", "at the start of March 2026", "in mid-March 2026", "in late March 2026",
    "at the end of March 2026",
])  # fmt: skip
def test_two_numbers_are_never_both_shown_for_a_period_told_loosely(says, when: str):
    claim = f"There were {{n}} calls on Item 1 {when}."
    fine = [n for n in (4, 5, 6, 8, 10, 14) if not says(claim, "calls", ONE | HALF, n=n)]
    assert len(fine) < 2
    first = "There were {n} calls on Item 1 between March 1, 2026 and March 15, 2026."
    assert says(first, "calls", {**ONE, **HALF}) == ""  # its two ends are told


@pytest.mark.parametrize("when", [
    "at the close of March 2026", "in the opening days of March 2026", "midway through March 2026",
    "in the latter part of March 2026", "in part of March 2026", "on weekdays in March 2026",
    "in the days around March 10, 2026", "in the week around March 10, 2026",
    "in the days up to March 10, 2026", "in the days either side of March 10, 2026",
    "in late February and early March 2026", "between about March 5 and March 15, 2026",
    "in March 2026, mostly at the start", "in March 2026 up to the 10th",
])  # fmt: skip
def test_a_number_is_open_over_days_that_code_does_not_read(says, when: str):
    searches = [{}, MARCH, HALF, _over(1, 11), _over(8, 13), _over(16, 30), _over(21, 30)]
    for n in range(2, 20):
        claim = f"There were {n} calls on Item 1 {when}."
        assert not [f for f in searches if not says(claim, "calls", {**ONE, **f})], n


@pytest.mark.parametrize("when", [
    "in March 2026", "in all of March 2026", "in the month of March 2026",
    "from early March to late March 2026",
])  # fmt: skip
def test_a_whole_month_is_counted_whole(says, when: str):
    march = {"after": "2026-03-01 00:00", "before": "2026-04-01 00:00"}
    assert says(f"There were 14 calls on Item 1 {when}.", "calls", {**ONE, **march}) == ""
    assert says(f"There were 13 calls on Item 1 {when}.", "calls", {**ONE, **march})


def test_a_search_alone_shows_nothing_of_a_month_that_what_it_found_is_not_of(says):
    march, days = {"after": "2026-03-01 00:00", "before": "2026-04-01 00:00"}, _over(1, 6)
    for when in ("in April 2026", "in January 2026", "in March 2027", "in late March 2026",
                 "at the close of March 2026"):  # fmt: skip
        for f in ({}, days):
            assert says(f"There was a call on Item 1 {when}.", "calls", {**ONE, **f}), when
    assert says("There was a call on Item 1 in March 2026.", "calls", {**ONE, **march}) == ""
    assert says("There was a call on Item 1 in early March 2026.", "calls", {**ONE, **days}) == ""


@pytest.mark.parametrize(("when", "right"), [
    # code reads no first or last day in these, or they leave some days out
    ("up to March 15, 2026", 0), ("as of March 15, 2026", 0), ("ahead of March 15, 2026", 0),
    ("in the run-up to March 15, 2026", 0), ("from March 15, 2026 onward", 0),
    ("from March 15, 2026 on", 0), ("from March 8 to March 15", 0),
    ("over the weekend of March 14, 2026", 0), ("from the 1st to the 15th of March 2026", 0),
    ("on the 15th and 29th of March 2026", 0), ("within 24 hours of March 15, 2026", 0),
    ("between the start of the month and March 15, 2026", 0),
    ("from the beginning of the month through March 15, 2026", 0),
    ("in March 2026, excluding weekends", 0), ("in March 2026, except on March 15", 0),
    ("in March 2026, not counting March 15", 0), ("starting in March 2026", 0),
    ("ending in March 2026", 0), ("on March 15, 2026 before noon", 0),
    ("late on March 15, 2026", 0), ("early on March 15, 2026", 0),
    ("overnight on March 15, 2026", 0), ("no later than March 15, 2026", 0),
    # the days named one by one, and none between them
    ("on March 15 and March 29, 2026", 4), ("on March 15 and 29, 2026", 4),
    ("on both March 15 and March 29, 2026", 4), ("on March 8, March 15 and March 29, 2026", 5),
    ("on March 8, 15 and 29, 2026", 5),
    ("on March 15, 2026", 2), ("on the 15th of March 2026", 2), ("on Mar. 15, 2026", 2),
    ("on or about March 15, 2026", 2), ("in March 2026", 8), ("by March 15, 2026", 6),
    ("from March 8, 2026 to March 15, 2026", 4),
])  # fmt: skip
def test_a_day_that_ends_or_opens_a_span_is_not_counted_alone(when: str, right: int):
    p = _phone()
    p.account("+16465550122", "Phone", tie="noor")
    for i, day in enumerate(["02-20 10:00", "03-03 10:00", "03-08 10:00", "03-14 10:00",
                             "03-15 14:00", "03-15 15:00", "03-22 11:00", "03-29 12:00",
                             "03-29 16:00", "04-02 10:00"]):  # fmt: skip
        p.call(day, 60 + i)
    s = used(p, "calls")
    told = ["QUILL called ADEYEMI {} {}.", "There {} between QUILL and ADEYEMI {}."]
    for claim, words in zip(told, ({1: "once", 2: "twice"}, {1: "was one call"}), strict=True):
        shown = []
        for n in range(1, 11):
            how = words.get(n) or (f"{n} times" if 2 in words else f"were {n} calls")
            c = claim.format(how, when)
            if not p.refused(c, part(c, "shown", searches=[s])):
                shown.append(n)
        assert shown == ([right] if right else []), claim

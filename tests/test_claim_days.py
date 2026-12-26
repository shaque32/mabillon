"""When a claim says things happened (core/audit/claim_days.py): order, gaps in words and in days,
days counted from an event of the document, parts of the day, zones and told times. Each reading
has an answer it refuses and the nearest one it lets through. All people and texts are made up."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from core.audit.claim_days import document_events, told, word_clocks
from core.audit.claim_times import amounts, fits_gap
from tests.test_claim_search_checks import Phone, part

S, D = "shown", "differs"


@pytest.fixture
def phone() -> tuple[Phone, dict[str, str]]:
    p = Phone()
    p.person("noor", "Noor Adair")
    p.account("+16465550122", "Phone", tie="noor")
    p.account("+16465550122", "SMS", tie="noor")
    return p, {
        "ask": p.message("03-02 18:30", "bring the paint on friday"),
        "call": p.call("03-02 18:41", 240),
        "back": p.call("03-02 18:47", 60, way="incoming"),
        "late": p.message("03-03 00:20", "still up?"),
        "next": p.message("03-03 09:00", "paint is in the shed", out=True),
        "week": p.call("03-09 12:00", 30),
        "sat": p.message("03-14 13:00", "come sunday at 930"),
    }


def refused(world: tuple[Phone, dict[str, str]], *parts: tuple, document: str = "") -> str:
    p, ids = world
    rows = []
    for words, finding, *keys in parts:
        more = keys.pop() if keys and isinstance(keys[-1], dict) else {}
        cited = [
            (ids[k], p.conn.execute("SELECT body FROM messages WHERE id=?", (ids[k],)).fetchone())
            for k in keys
        ]
        rows.append(part(words, finding, *((i, b[0] if b else "") for i, b in cited), **more))
    check = AnswerCheck(p.conn)
    check.who.document = document
    claim = " ".join(words for words, *_ in parts)
    return " / ".join(check.problems(claim, ClaimAnswer.model_validate({"parts": rows})))


# ---------------------------------------------------------------- order


@pytest.mark.parametrize(
    ("claim", "keys", "why"),
    [
        ("On March 2, 2026, QUILL called ADAIR after ADAIR texted her.", ("ask", "call"), ""),
        ("On March 2, 2026, QUILL called ADAIR before ADAIR texted her.", ("ask", "call"), "after"),
        ("On March 2, 2026, QUILL called ADAIR within 15 minutes of ADAIR's text.",
         ("ask", "call"), ""),
        ("On March 2, 2026, QUILL called ADAIR within 5 minutes of ADAIR's text.",
         ("ask", "call"), "apart"),
        ("ADAIR's text to QUILL on March 2, 2026 preceded her call to ADAIR.", ("ask", "call"), ""),
        ("ADAIR's text to QUILL on March 2, 2026 followed her call to ADAIR.",
         ("ask", "call"), "came after"),
    ],
)  # fmt: skip
def test_records_stand_in_the_order_the_claim_gives(phone, claim, keys, why) -> None:  # noqa: ANN001
    got = refused(phone, (claim, S, *keys))
    assert why in got if why else not got


def test_then_needs_the_record_before_it(phone) -> None:  # noqa: ANN001
    first = ("On March 2, 2026, QUILL called ADAIR.", S, "call")
    assert not refused(phone, first, ("ADAIR then called QUILL.", S, "back"))
    alone = ("On March 2, 2026, ADAIR texted QUILL.", "open")
    # nothing cited stands before it, so nothing cited contradicts it
    assert not refused(phone, alone, ("QUILL then called ADAIR.", S, "call"))
    turned = ("On March 2, 2026, ADAIR called QUILL.", S, "back")
    assert "'then' puts" in refused(phone, turned, ("QUILL then called ADAIR.", S, "call"))


def test_the_next_call_has_none_of_its_kind_before_it(phone) -> None:  # noqa: ANN001
    first = ("QUILL called ADAIR on March 2, 2026.", S, "call")
    said = "The next call between QUILL and ADAIR was on March {}, 2026."
    assert "is not so" in refused(phone, first, (said.format(9), S, "week"))
    assert "is not so" not in refused(phone, first, (said.format(2), S, "back"))


# ---------------------------------------------------------------- gaps


@pytest.mark.parametrize(
    ("words", "key", "ok"),
    [
        ("Minutes later, QUILL called ADAIR.", "call", True),
        ("Hours later, QUILL called ADAIR.", "call", False),
        ("Within the hour, QUILL called ADAIR.", "call", True),
        ("Eleven minutes later, QUILL called ADAIR.", "call", True),
        ("Eight minutes later, QUILL called ADAIR.", "call", False),
        ("About ten minutes later, QUILL called ADAIR.", "call", True),
        ("The next day, QUILL texted ADAIR.", "next", True),
        ("Two days later, QUILL texted ADAIR.", "next", False),
        ("A week later, QUILL called ADAIR.", "week", True),
        ("The next day, QUILL called ADAIR.", "week", False),
        ("Two weeks to the day later, QUILL called ADAIR.", "week", False),
        ("That same night, ADAIR texted QUILL.", "late", True),
        ("That same day, QUILL called ADAIR.", "week", False),
    ],
)
def test_gaps_in_words_and_in_days(phone, words: str, key: str, ok: bool) -> None:  # noqa: ANN001
    got = refused(phone, ("ADAIR texted QUILL on March 2, 2026.", S, "ask"), (words, S, key))
    assert bool(got) is not ok, got


@pytest.mark.parametrize(
    ("said", "seconds", "ok"),
    [
        ("five minutes later", 350, True),
        ("five minutes later", 420, False),
        ("about five minutes later", 370, True),
        ("exactly five minutes later", 400, False),
        ("forty minutes later", 2600, True),
        ("forty minutes later", 2800, False),
        ("less than ten minutes later", 700, False),
        ("within ten minutes after", 500, True),
        ("a quarter of an hour later", 900, True),
        ("a quarter of an hour later", 3600, False),
    ],
)
def test_a_number_of_minutes_is_off_by_rounding_only(said: str, seconds: int, ok: bool) -> None:
    (amount,) = amounts(f"noor called {said}.")
    assert fits_gap(amount, [seconds]) is ok


# ---------------------------------------------------------------- the document's events

DOCUMENT = (
    'On March 7, 2026, two men took a trailer from a yard (the "THEFT").\n'
    "Officers searched a shed on March 12, 2026, and again on May 2, 2027, and June 1, 2027"
    ' (the "SEARCH").'
)


def test_the_document_gives_the_day_of_what_it_names() -> None:
    events = document_events(DOCUMENT)
    assert events["theft"].first == events["theft"].last == date(2026, 3, 7)
    assert "search" not in events  # three dates: which one is not certain


def test_days_count_from_an_event_of_the_document(phone) -> None:  # noqa: ANN001
    right, wrong = ("Two days after the THEFT", "Four days after the THEFT")
    rest = ", QUILL called ADAIR."
    assert not refused(phone, (right + rest, S, "week"), document=DOCUMENT)
    assert "March 7, 2026" in refused(phone, (wrong + rest, S, "week"), document=DOCUMENT)
    assert "count" not in refused(phone, (wrong + rest, S, "week"))  # no document, no reading
    unsure = ("Four days after the SEARCH" + rest, S, "week")
    assert not refused(phone, unsure, document=DOCUMENT)


# ---------------------------------------------------------------- part of the day, month


@pytest.mark.parametrize(
    ("claim", "key", "ok"),
    [
        ("On the evening of March 2, 2026, QUILL called ADAIR.", "call", True),
        ("On the morning of March 2, 2026, QUILL called ADAIR.", "call", False),
        ("On the night of March 2, 2026, ADAIR texted QUILL.", "late", True),
        ("Around noon on March 9, 2026, QUILL called ADAIR.", "week", True),
        ("Shortly before midnight on March 9, 2026, QUILL called ADAIR.", "week", False),
        ("In March 2026, QUILL called ADAIR.", "week", True),
        ("In April 2026, QUILL called ADAIR.", "week", False),
        ("In 2025, QUILL called ADAIR.", "week", False),
        ("At 12:00 p.m. on March 9, 2026, QUILL called ADAIR.", "week", True),
        ("In early March 2026, QUILL called ADAIR.", "week", True),
        ("In late March 2026, QUILL called ADAIR.", "week", False),
        ("On the ninth of March, QUILL called ADAIR.", "week", True),
        ("On the sixth of March, QUILL called ADAIR.", "week", False),
    ],
)
def test_the_part_of_the_day_and_the_month(phone, claim: str, key: str, ok: bool) -> None:  # noqa: ANN001
    got = refused(phone, (claim, S, key))
    assert bool(got) is not ok, got


def test_an_hour_and_its_day_are_of_one_record(phone) -> None:  # noqa: ANN001
    said = "QUILL called ADAIR at 6:41 p.m. on March {}, 2026 and at 12:00 p.m. on March {}, 2026."
    assert not refused(phone, (said.format(2, 9), S, "call", "week"))
    assert "of another day" in refused(phone, (said.format(9, 2), S, "call", "week"))


def test_a_time_written_in_words() -> None:
    (clock,) = word_clocks("a little after nine in the morning, two minutes after one that asked")
    assert clock.fits(9 * 60 + 20) and not clock.fits(21 * 60)


# ---------------------------------------------------------------- zones


@pytest.mark.parametrize(
    ("claim", "ok"),
    [
        ("At 11:00 a.m. on March 9, 2026, in the Central time zone, QUILL called ADAIR.", True),
        ("At 12:00 p.m. on March 9, 2026, in the Central time zone, QUILL called ADAIR.", False),
        ("At 12:00 p.m. on March 9, 2026, QUILL called ADAIR.", True),
    ],
)
def test_a_zone_said_elsewhere_in_the_sentence(phone, claim: str, ok: bool) -> None:  # noqa: ANN001
    assert bool(refused(phone, (claim, S, "week"))) is not ok


def _unknown_zone() -> tuple[Phone, dict[str, str]]:
    p = Phone(zone=None)
    return p, {
        "text": p.message("03-10 01:15", "bring the ladder"),
        "here": p.message("03-12 14:00", "its 8am here in denver"),
    }


def test_a_time_does_not_differ_while_some_zone_fits_it() -> None:
    because = {"why": "The record stands on March 10."}
    claim = "On March {}, 2026, NOOR texted the phone."
    got = refused(_unknown_zone(), (claim.format(9), D, "text", because))
    assert "zone of p1 is not known" in got
    assert "zone of p1" not in refused(_unknown_zone(), (claim.format(7), D, "text", because))


def test_a_zone_to_confirm_needs_what_points_to_it(phone) -> None:  # noqa: ANN001
    world = _unknown_zone()
    claim = "On March 9, 2026, at 7:15 p.m., NOOR texted the phone."

    def ask(because: str, w: tuple[Phone, dict[str, str]], key: str) -> str:
        zone = {"phone": "p1", "zone": "America/Denver", "because": because}
        return refused(w, (claim, "confirm", key, {"confirm": zone}))

    pointed = ask(f"{world[1]['here']} says it is 8am in Denver.", world, "text")
    assert pointed != ask("It fits.", world, "text")
    assert "zone" in ask("It fits.", world, "text")
    assert "zone" in ask("It fits.", phone, "week")  # its zone is in the file


# ---------------------------------------------------------------- what a message itself names


def test_told_days_and_hours() -> None:
    saturday = datetime(2026, 3, 14, 13, 0)
    got = told([("come sunday at 930", saturday)])
    assert got.days == {(2026, 3, 15)} and got.minutes == {570, 1290}
    assert told([("tomorrow noon", saturday)]).days == {(2026, 3, 15)}
    assert told([("tomorrow noon", saturday)]).minutes == {720}
    assert told([("back on the 27th", saturday)]).near(False) >= {(2026, 3, 27)}
    assert not told([("need 4 of the big ones, box 930", saturday)]).minutes


@pytest.mark.parametrize(
    ("claim", "ok"),
    [
        ("On March 14, 2026, ADAIR asked QUILL to come on March 15, 2026, at 9:30 a.m.", True),
        ("On March 14, 2026, ADAIR asked QUILL to come on March 14, 2026, at 9:30 a.m.", False),
        ("On March 14, 2026, ADAIR asked QUILL to come on March 15, 2026, at 8:30 a.m.", False),
        ("On March 14, 2026, ADAIR asked QUILL to come the next day.", True),
        ("On March 14, 2026, ADAIR asked QUILL to come that same day.", False),
    ],
)
def test_a_told_day_is_not_the_day_of_sending(phone, claim: str, ok: bool) -> None:  # noqa: ANN001
    got = refused(phone, (claim, S, "sat"))
    assert bool(got) is not ok, got


# ---------------------------------------------------------------- "differs"


def test_what_stands_in_time_as_the_claim_says_does_not_differ(phone) -> None:  # noqa: ANN001
    first = ("ADAIR texted QUILL on March 2, 2026.", S, "ask")
    rest = ("QUILL called ADAIR.", S, "call")
    so = refused(phone, first, ("Eleven minutes later,", D, "ask", "call"), rest)
    assert "does not differ" in so
    assert "does not differ" not in refused(
        phone, first, ("Three hours later,", D, "ask", "call"), rest
    )

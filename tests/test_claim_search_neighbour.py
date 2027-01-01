"""What the record next door does not show: the length, the words or the number of the one a claim
tells of, a count that a narrow search cut short, and a record that is not there at all. Beside each
wrong answer stand right ones that look like it. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_who import Reading
from core.audit.record_search import RecordSearch
from tests.test_claim_search_checks import CHOSEN, NOOR, OTTO, Phone, part, used
from tests.test_claim_search_events import _check, _cited

Case = tuple[Phone, dict[str, str]]


@pytest.fixture(scope="module")
def case() -> Case:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    for app in ("SMS", "Phone"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    ids = {
        "ask": p.message("03-04 09:12", "is the red kayak still for sale", out=True),
        "yes": p.message("03-04 09:15", "Still here."),
        "fine": p.message("03-04 09:16", "It is, come see it"),
        "ring": p.call("03-04 09:20", 118),
        "again": p.call("03-04 09:52", 31),
        "bare": p.call("03-04 11:00", None),
        "lind": p.call("03-04 11:06", 75, way="incoming", far=OTTO),
        "back": p.call("03-04 12:30", 112, way="incoming"),
        "code": p.message("03-05 15:57", "Kiteline login code 20424", far="+16465550199"),
        "miss": p.call("03-06 10:28", 0, way="missed"),
        "mail": p.call("03-06 10:30", 40, way="incoming"),
    }
    return p, ids


def _why(case: Case, *parts: tuple[str, str, str]) -> str:
    p, ids = case
    return _check(
        p,
        " ".join(words for words, _, _ in parts),
        *(part(w, f, *_cited(p, tuple(ids[i] for i in on.split()))) for w, f, on in parts),
    )


ON = "on March 4, 2026,"


@pytest.mark.parametrize(
    "parts",
    [
        # the act rests on one call, its length on the next
        [(f"QUILL texted ADEYEMI at 9:12 a.m. {ON}", "shown", "ask"),
         ("and eight minutes afterwards she rang him", "shown", "ask ring"),
         ("for 31 seconds.", "shown", "again")],
        [(f"QUILL called ADEYEMI at 11:00 a.m. {ON}", "shown", "bare"),
         ("and the call went on for 31 seconds.", "shown", "again")],
        [(f"ADEYEMI phoned QUILL at 12:30 p.m. {ON}", "shown", "back"),
         ("for precisely two minutes.", "shown", "ring")],
        [(f"QUILL dialed ADEYEMI at 9:20 a.m. {ON}", "shown", "ring"),
         ("and stayed connected for 75 seconds.", "shown", "lind")],
        # and the words of another message
        [(f"ADEYEMI sent QUILL a text at 9:16 a.m. {ON}", "shown", "fine"),
         ('that was a single line, "Still here."', "shown", "yes")],
        [(f"Three minutes after her question {ON}", "shown", "ask yes"),
         ("ADEYEMI wrote to QUILL,", "shown", "yes"),
         ('"It is, come see it."', "shown", "fine")],
    ],
)  # fmt: skip
def test_a_length_or_a_quote_of_the_next_record_is_refused(
    case: Case, parts: list[tuple[str, str, str]]
) -> None:
    assert _why(case, *parts)


@pytest.mark.parametrize(
    "parts",
    [
        [(f"QUILL texted ADEYEMI at 9:12 a.m. {ON}", "shown", "ask"),
         ("and eight minutes afterwards she rang him", "shown", "ask ring"),
         ("for 118 seconds.", "shown", "ring")],
        [(f"QUILL called ADEYEMI at 9:20 a.m. {ON}", "shown", "ring"),
         ("for about two minutes,", "shown", "ring"),
         ("and a call from LIND at 11:06 a.m. ran 75 seconds.", "shown", "lind")],
        [(f"QUILL called ADEYEMI at 9:20 a.m. {ON}", "shown", "ring"),
         ("and again at 9:52 a.m.,", "shown", "ring again"),
         ("that time for 31 seconds.", "shown", "again")],
        [(f"QUILL called ADEYEMI at 11:00 a.m. {ON}", "shown", "bare"),
         ("and the call went on for 31 seconds.", "open", "again")],
        [(f"QUILL asked {ON} if the kayak was still for sale,", "shown", "ask"),
         ('to which the reply was, "Still here."', "shown", "yes")],
        [(f"QUILL asked about the kayak at 9:12 a.m. {ON}", "shown", "ask"),
         ('and three minutes later ADEYEMI answered, "Still here."', "shown", "ask yes")],
        [(f"ADEYEMI sent QUILL a text at 9:15 a.m. {ON}", "shown", "yes"),
         ('that was a single line, "Still here."', "shown", "yes")],
    ],
)  # fmt: skip
def test_what_the_very_record_holds_passes(case: Case, parts: list[tuple[str, str, str]]) -> None:
    assert _why(case, *parts) == ""


# ---------------------------------------------------------------- a record that is not there


@pytest.mark.parametrize(
    ("parts", "why"),
    [
        ([("The Kiteline login code 20424 reached QUILL on March 5, 2026,", "shown", "code"),
          ("and was then forwarded to ADEYEMI.", "differs", "code")], "contradicts nothing"),
        ([(f"QUILL asked ADEYEMI about the kayak {ON}", "shown", "ask"),
          ("and ADEYEMI later called her about it.", "differs", "ask")], "contradicts nothing"),
        ([(f"QUILL called ADEYEMI at 9:20 a.m. {ON}", "shown", "ring"),
          ("and LIND sent her a text message that day.", "differs", "lind")], "a message: that"),
        # the record that is cited does speak of what differs
        ([(f"QUILL called ADEYEMI at 9:20 a.m. {ON}", "shown", "ring"),
          ("and LIND called her back at 12:30 p.m.", "differs", "back")], ""),
        ([(f"ADEYEMI called QUILL at 9:20 a.m. {ON}", "differs", "ring"),
          ("for 118 seconds.", "shown", "ring")], ""),
        ([("At 10:28 a.m. on March 6, 2026, a call from ADEYEMI", "shown", "miss"),
          ("was answered.", "differs", "miss")], ""),
        ([(f"At 9:12 a.m. {ON}", "shown", "ask"),
          ("ADEYEMI wrote back to QUILL.", "differs", "ask")], ""),
        ([(f"QUILL texted ADEYEMI at 9:12 a.m. {ON}", "shown", "ask"),
          ("and he never wrote back.", "differs", "yes")], ""),
    ],
)  # fmt: skip
def test_a_missing_record_is_open_and_no_difference(
    case: Case, parts: list[tuple[str, str, str]], why: str
) -> None:
    got = _why(case, *parts)
    assert why in got if why else got == ""


def test_a_quote_that_the_next_message_holds_does_not_differ(case: Case) -> None:
    asked = f"QUILL asked ADEYEMI about the kayak {ON}"
    said = 'and ADEYEMI answered, "It is, come see it."'
    assert "very words" in _why(case, (asked, "shown", "ask"), (said, "differs", "yes"))
    said = 'and ADEYEMI answered, "It was, come see it."'
    assert _why(case, (asked, "shown", "ask"), (said, "differs", "fine")) == ""


# ---------------------------------------------------------------- counts


def _five() -> tuple[Phone, list[str]]:
    p = Phone()
    ids = [p.call("03-07 15:30", 15, way="incoming"), p.call("03-07 15:32", 100, way="incoming")]
    return p, [*ids, p.call("03-07 15:36", 20), p.call("03-25 09:00", 61)]


@pytest.mark.parametrize(
    ("claim", "cited", "asked", "refused"),
    [
        ("There were two calls between QUILL and NOOR on March 7, 2026.", 2,
         {"direction": "incoming", "after": "2026-03-07", "before": "2026-03-07"}, True),
        ("There were three calls between QUILL and NOOR on March 7, 2026.", 3,
         {"after": "2026-03-07", "before": "2026-03-07"}, False),
        ("QUILL received two calls from NOOR on March 7, 2026.", 2,
         {"direction": "incoming", "after": "2026-03-07", "before": "2026-03-07"}, False),
        ("During March 2026, QUILL had three calls with NOOR, the earliest on March 7.", 3,
         {"after": "2026-03-01", "before": "2026-03-20"}, True),
        ("During March 2026, QUILL had four calls with NOOR, the earliest on March 7.", 4,
         {"after": "2026-03-01", "before": "2026-03-31"}, False),
    ],
)  # fmt: skip
def test_a_count_looks_past_a_search_that_left_calls_out(
    claim: str, cited: int, asked: dict[str, str], refused: bool
) -> None:
    p, ids = _five()
    got = p.refused(claim, part(claim, "shown", *ids[:cited], searches=[used(p, "calls", **asked)]))
    assert bool(got) == refused, got


def test_a_code_before_from_counts_nothing() -> None:
    p = Phone()
    a = p.message("03-07 11:45", "Paywell: 525288 is your code", far="729725")
    head, tail = (
        "QUILL was sent a Paywell code on March 7, 2026:",
        "525288 from 729725 at 11:45 a.m.",
    )
    cited = (a, "Paywell: 525288 is your code")
    got = p.refused(f"{head} {tail}", part(head, "shown", cited), part(tail, "shown", cited))
    assert "Paywell" in got and "no expert tied it" in got  # only the message names the service


# ---------------------------------------------------------------- numbers


def test_a_number_written_two_ways_is_the_same_number() -> None:
    p = Phone()
    a = p.call("03-07 20:35", 100, far="16465550188")
    b = p.call("03-07 20:41", 106, way="incoming", far="+16465550188")
    c = p.call("03-07 20:50", 30, way="incoming", far=OTTO)
    first = "QUILL called 646-555-0188 at 8:35 p.m. on March 7, 2026, and at 8:{} p.m. a call came"
    for other, at, why in ((b, 41, "one and the same number"), (c, 50, "")):
        head, tail = first.format(at), "from the same number."
        got = p.refused(
            f"{head} {tail}", part(head, "shown", a, other), part(tail, "differs", a, other)
        )
        assert why in got if why else got == ""


def test_the_number_of_a_blank_receiver_is_open() -> None:
    p = Phone()
    a = p.message("03-07 14:13", "did you get this one")
    head, tail = "ADEYEMI texted QUILL", "at her number 646-555-0111"
    when = "on March 7, 2026, at 2:13 p.m."
    p.person("noor", "Noor Adeyemi")
    cited = (a, "did you get this one")

    def why() -> str:
        return p.refused(
            f"{head} {tail} {when}", *(part(w, "shown", cited) for w in (head, tail, when))
        )

    assert why() == ""
    p.conn.execute("DELETE FROM message_recipients")
    assert "does not hold the number it was sent to" in why()


# ---------------------------------------------------------------- words read for what they are


def test_mr_and_ms_belong_to_the_name() -> None:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    a = p.message("03-07 14:13", "move it behind the shed tonight", out=True)
    claim = 'Ms. Quill wrote to Mr. Adeyemi on March 7, 2026, "move it behind the shed tonight."'
    read = Reading(RecordSearch(p.conn), claim)
    assert len(read.events) == 1
    assert [claim[x.start : x.end] for x in read.people] == ["Ms. Quill", "Mr. Adeyemi"]
    cited = (a, "move it behind the shed tonight")
    # "Mr. Adeyemi", of a Noor Adeyemi, may be somebody else: that is for an expert to say
    assert "no expert tied it" in p.refused(claim, part(claim, "shown", cited))
    bare = claim.replace("Ms. ", "").replace("Mr. ", "")
    assert p.refused(bare, part(bare, "shown", cited)) == ""
    turned = claim.replace("Ms. Quill", "X").replace("Mr. Adeyemi", "Ms. Quill")
    turned = turned.replace("X", "Mr. Adeyemi")
    assert "went the other way" in p.refused(turned, part(turned, "shown", cited))


def test_a_number_is_whose_it_is_whoever_holds_the_phone() -> None:
    p = Phone()
    p.message("03-06 21:40", "its kirill, using veras phone til sunday, mine broke", out=True)
    a = p.message("03-07 10:15", "can you open the bay early", out=True)
    cited = (a, "can you open the bay early")
    claim = "A text from {} on March 7, 2026, asked NOOR to open the bay early."
    whose, who = claim.format("QUILL's number"), claim.format("QUILL")
    assert p.refused(whose, part(whose, "shown", cited)) == ""
    assert "somebody else was using" in p.refused(who, part(who, "shown", cited))


def test_a_mailbox_is_no_message_of_its_owner() -> None:
    p = Phone()
    a = p.message("03-07 10:15", "the invoice is in ur email")
    claim = "NOOR texted QUILL on March 7, 2026, that the invoice was in QUILL's email."
    head, tail = claim[: claim.index("the invoice")].strip(), "the invoice was in QUILL's email."
    cited = (a, "the invoice is in ur email")
    assert p.refused(claim, part(head, "shown", cited), part(tail, "shown", cited)) == ""


def test_a_text_each_way_told_in_one_part() -> None:
    p = Phone()
    a = p.message("03-07 10:15", "the coils are under the tarp", out=True)
    b = p.message("03-09 16:20", "bring the heavy ones")
    cited = ((a, "the coils are under the tarp"), (b, "bring the heavy ones"))
    claim = "QUILL texted NOOR on March 7, 2026, and he texted her on March 9."
    assert p.refused(claim, part(claim, "shown", *cited)) == ""
    claim = "QUILL texted NOOR on March 7 and March 9, 2026."
    assert "went the other way" in p.refused(claim, part(claim, "shown", *cited))


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("QUILL and NOOR had a call for 96 seconds that came in at 1:40 p.m. on March 7, 2026, and"
         " for 105 seconds at 1:46 p.m.", ""),
        ("After QUILL missed a call at 1:30 p.m. on March 7, 2026, a 96-second call came in at"
         " 1:40 p.m.", ""),
        ("A call came in at 1:40 p.m. on March 7, 2026, and it ran 105 seconds.", "not 105"),
    ],
)  # fmt: skip
def test_the_length_goes_with_its_own_hour(claim: str, why: str) -> None:
    p = Phone()
    a = p.call("03-07 13:30", 0, way="missed")
    b = p.call("03-07 13:40", 96, way="incoming")
    c = p.call("03-07 13:46", 105)
    got = p.refused(claim, part(claim, "shown", *([a, b] if "missed" in claim else [b, c])))
    assert why in got if why else got == ""


def test_none_ran_past_an_amount() -> None:
    p, ids = _five()
    days = {"after": "2026-03-07", "before": "2026-03-07"}
    claim = "QUILL and NOOR had three calls on March 7, 2026, with none running past {} seconds."
    for n, refused in ((100, False), (60, True)):
        said = claim.format(n)
        got = p.refused(said, part(said, "shown", *ids[:3], searches=[used(p, "calls", **days)]))
        assert bool(got) == refused, got


def test_an_hour_in_words_is_a_time_of_day() -> None:
    p = Phone(CHOSEN)
    a = p.call("03-07 00:06", 733)
    who, when = "NOOR rang QUILL", "at six minutes past midnight on March 7, 2026."
    assert p.refused(f"{who} {when}", part(who, "differs", a), part(when, "shown", a)) == ""
    when = "on March 7, 2026."
    got = p.refused(f"{who} {when}", part(who, "differs", a), part(when, "shown", a))
    assert "no time of day" in got


def test_an_incoming_call_was_taken_where_missed_ones_are_marked() -> None:
    p = Phone()
    p.call("03-07 09:00", 15, way="missed")  # a log that times the ringing
    a, b = p.call("03-07 10:00", 91, way="incoming"), p.call("03-07 11:00", 91)
    claim = "NOOR's call at 10:00 a.m. on March 7, 2026, was picked up."
    assert p.refused(claim, part(claim, "shown", a)) == ""
    claim = "QUILL's call at 11:00 a.m. on March 7, 2026, connected."
    assert "no call it cites has a length" in p.refused(claim, part(claim, "shown", b))

"""Ordinary words of a claim: a number taken out of its role, a feast, a season, a part of a month,
a clock of another country, a month where a name stands, one text on two records, and a count of all
somebody did whose phone is not here. Each wrong one beside its right twin. Every name, number and
text is made up."""

from __future__ import annotations

import pytest

from tests.test_claim_search_checks import OTTO, Phone, part, used
from tests.test_claim_search_counting import _calls, _says
from tests.test_claim_search_counting import _phone as _logs
from tests.test_claim_search_wrong_details import _phone

DIAZ = "+15555550166"
ALL = "from March 4 through March 8, 2026"

# what a message says; what a claim may say of it; what it may not
ROLES: dict[str, tuple[list[str], list[str]]] = {
    "bring 4": (["asking for four"], ["asking for four or five", "asking for four and five",
                                      "asking for four, or five"]),
    "bring four": (["asking for 4"], ["asking for four or five"]),
    "bring 4 or 5": (["asking for four or five"], ["asking for five or six"]),
    "got 7 of the 10": (["saying he had 7", "saying he had 7 of the 10"],
                        ["saying he had 10", "saying he had all 10"]),
    "need 10 have 7": (["saying he needed 10", "saying he had 7"],
                       ["saying he needed 7", "saying he had 10"]),
    "paid 200 owe 300": (["saying he owed $300", "saying he paid $200"],
                         ["saying he owed $200", "saying he paid $300"]),
    "send 5-10 grams": (["asking for 5-10 grams", "asking for 5 to 10 grams",
                         "asking for at least 5 grams", "asking for up to 10 grams"],
                        ["asking for 5 grams", "asking for 10 grams",
                         "asking for at least 10 grams"]),
    "not 300, 500": (["asking for $500"], ["asking for $300"]),
}  # fmt: skip


def _one(text: str, claim: str, far: str = "") -> str:
    p = _phone()
    if far:
        p.person("marco", "Marco Diaz")
        p.account(DIAZ, tie="marco")
    a = p.message("03-04 10:00", text, **({"far": DIAZ} if far else {}))
    return p.refused(claim, part(claim, "shown", (a, text)))


@pytest.mark.parametrize(
    ("text", "said", "right"),
    [(t, s, r) for t, both in ROLES.items() for r, some in zip((True, False), both, strict=True)
     for s in some],
)  # fmt: skip
def test_a_number_keeps_the_words_that_say_what_it_is(text: str, said: str, right: bool):
    why = _one(text, f"On March 4, 2026, ADEYEMI texted QUILL, {said}.")
    assert (why == "") is right, why


# the message is of Wednesday, March 4, 2026, 10:00 a.m. in New York
@pytest.mark.parametrize(("when", "right"), [
    ("on March 4, 2026", True), ("in the first week of March 2026", True),
    ("in early March 2026", True), ("on a weekday in March 2026", True),
    ("shortly after March 3, 2026", True), ("in the spring of 2026", True),
    ("at 10:00 a.m. ET on March 4, 2026", True),
    ("in the second half of March 2026", False), ("in the second week of March 2026", False),
    ("in the third week of March 2026", False), ("on Christmas Day 2025", False),
    ("on New Year's Day 2026", False), ("on Valentine's Day 2026", False),
    ("at Easter 2026", False), ("on Halloween", False), ("just after Christmas", False),
    ("on Thanksgiving Day 2025", False), ("on Memorial Day 2026", False),
    ("on a weekend", False), ("over the weekend", False), ("in the fall", False),
    ("in the spring of 2025", False), ("shortly before March 20, 2026", False),
    ("at 10:00 CET on March 4, 2026", False),
    ("at 10:00 a.m. Paris time on March 4, 2026", False),
])  # fmt: skip
def test_a_named_time_is_read_or_open(when: str, right: bool):
    why = _one("need 300 asap", f"ADEYEMI texted QUILL {when}, asking for $300.")
    assert (why == "") is right, why


@pytest.mark.parametrize(("day", "when"), [
    ("11-26 10:00", "on Thanksgiving Day 2026"), ("12-25 10:00", "on Christmas Day 2026"),
    ("12-24 10:00", "on Christmas Eve"), ("12-22 10:00", "around Christmas 2026"),
    ("03-07 10:00", "over the weekend"),
    ("10-14 10:00", "in the fall of 2026"), ("03-20 10:00", "in the second half of March 2026"),
])  # fmt: skip
def test_the_same_words_pass_on_a_record_of_that_time(day: str, when: str):
    claim = f"ADEYEMI texted QUILL {when}, asking for $300."
    for at, right in ((day, True), ("06-10 10:00", False)):
        p = _phone()
        p.conn.execute("UPDATE sources SET imported_at_utc = '2027-01-04T12:00:00Z'")
        a = p.message(at, "need 300 asap")
        why = p.refused(claim, part(claim, "shown", (a, "need 300 asap")))
        assert (why == "") is right, why


def _two(claim: str, cut: tuple[str, str] | None = None, last_alone: bool = False) -> str:
    p = _phone()
    a = p.message("03-04 10:00", "where are you"), "where are you"
    b = p.message("03-04 18:00", "need 300 asap"), "need 300 asap"
    if cut:
        return p.refused(claim, part(cut[0], "shown", a), part(cut[1], "shown", b))
    return p.refused(claim, part(claim, "shown", *([b] if last_alone else [a, b])))


@pytest.mark.parametrize("claim", [
    "At 10:00 a.m. on March 4, 2026, ADEYEMI texted QUILL asking for $300.",
    "ADEYEMI texted QUILL at 10:00 a.m. on March 4, 2026, asking for $300.",
    "ADEYEMI texted QUILL on March 4, 2026, asking where QUILL was and asking for $300.",
    'On March 4, 2026, ADEYEMI texted QUILL "where are you" and "need 300 asap" in one message.',
])  # fmt: skip
def test_one_text_rests_on_one_record(claim: str):
    assert _two(claim)


def test_one_text_cut_in_two_rests_on_one_record():
    cut = "ADEYEMI texted QUILL on March 4, 2026, asking where QUILL was", "and asking for $300."
    assert _two(" ".join(cut), cut)


@pytest.mark.parametrize("claim", [
    'On March 4, 2026, ADEYEMI texted QUILL "where are you" and "need 300 asap".',
    'On March 4, 2026, ADEYEMI sent QUILL two messages, "where are you" and "need 300 asap".',
    "On March 4, 2026, ADEYEMI texted QUILL at 10:00 a.m. asking where QUILL was, and at 6:00 p.m."
    " asking for $300.",
])  # fmt: skip
def test_two_texts_may_rest_on_two(claim: str):
    assert _two(claim) == ""


def test_the_one_text_that_holds_it_passes():
    claim = "At 6:00 p.m. on March 4, 2026, ADEYEMI texted QUILL asking for $300."
    assert _two(claim, last_alone=True) == ""


@pytest.mark.parametrize(
    "name", "June May April August January March Christmas Mar Easter Friday".split()
)
def test_a_month_where_a_name_stands_is_a_name(name: str):
    for claim in (f"{name} texted QUILL on March 4, 2026, asking for $300.",
                  f"On March 4, 2026, {name} texted QUILL."):  # fmt: skip
        assert _one("need 300 asap", claim)


@pytest.mark.parametrize("claim", [
    "On March 4, 2026, QUILL got a text from Christmas.",
    "On March 4, 2026, QUILL received a text from June.",
])  # fmt: skip
def test_nor_is_it_one_after_from(claim: str):
    assert _one("need 300 asap", claim)


def test_a_verb_is_no_name():
    said = "On March 4, 2026, ADEYEMI texted QUILL, telling QUILL that Max would pay $300."
    assert _one("Max it now. 300 ok", said)
    assert _one("max will pay 300", said) == ""


@pytest.mark.parametrize(("name", "right"), [
    ("Marco Diaz", True), ("DIAZ", True), ("Marco", True), ("M. Diaz", True), ("Mr. Diaz", True),
    ("Mario Diaz", False), ("Mark Diaz", False), ("Marco Diaz Jr.", False), ("Mar", False),
])  # fmt: skip
def test_a_name_is_the_tied_person_s(name: str, right: bool):
    why = _one("need 300 asap", f"On March 4, 2026, {name} texted QUILL asking for $300.", "diaz")
    assert (why == "") is right, why


@pytest.mark.parametrize(("said", "which", "right"), [
    ("ADEYEMI made two calls", "in", False), ("ADEYEMI placed two calls", "in", False),
    ("ADEYEMI called twice", "in", False), ("ADEYEMI received three calls", "out", False),
    ("ADEYEMI had five calls", "both", False), ("ADEYEMI's phone got three calls", "out", False),
    ("LIND received two calls", "lind", False), ("ADEYEMI made two phone calls", "in", False),
    ("ADEYEMI made two calls from his phone", "in", False),
    ("ADEYEMI made two calls to other numbers", "in", False),
    ("ADEYEMI made two phone calls to QUILL", "in", True),
    ("ADEYEMI called QUILL twice", "in", True), ("ADEYEMI made two calls to QUILL", "in", True),
    ("ADEYEMI received three calls from QUILL", "out", True),
    ("QUILL's phone received two calls from ADEYEMI", "in", True),
    ("QUILL received two calls", "in", True),
    ("There were five calls between QUILL and ADEYEMI", "both", True),
    ("QUILL's phone shows two calls from ADEYEMI", "in", True),
])  # fmt: skip
def test_a_phone_shows_only_the_calls_of_its_own_user(said: str, which: str, right: bool):
    p: Phone = _logs()
    ids = {
        "in": _calls(p, "4 10:00", "5 10:00", way="incoming"),
        "out": _calls(p, "4 12:00", "6 12:00", "8 12:00"),
        "lind": _calls(p, "5 15:00", "7 15:00", far=OTTO),
    }
    ids["both"] = ids["in"] + ids["out"]
    search = used(p, "calls", after="2026-03-04", before="2026-03-08")
    why = _says(p, f"{said} {ALL}.", ids[which], search)
    assert (why == "") is right, why


@pytest.mark.parametrize(("name", "right"), [
    ("Marco Diaz", True), ("Diaz", True), ("MARCO DIAZ", True), ("Mr. Diaz", True),
    ("Mario Diaz", False), ("Mark Diaz", False),
    ("Maria Diaz", False), ("Otto Diaz", False), ("MARIO DIAZ", False), ("June Diaz", False),
])  # fmt: skip
@pytest.mark.parametrize("claim", [
    "{} texted QUILL on March 4, 2026.", "On March 4, 2026, {} texted QUILL.",
    "QUILL got a text from {} on March 4, 2026.",
])  # fmt: skip
def test_a_first_name_is_compared_wherever_it_stands(claim: str, name: str, right: bool):
    why = _one("need 300 asap", claim.format(name), "diaz")
    assert (why == "") is right, why

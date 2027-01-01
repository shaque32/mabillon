"""Which record each statement of a claim rests on (core/audit/claim_events.py) and what goes with
it: the document's own names (claim_terms.py), cut quotes (claim_quotes.py), time without contact
(claim_gaps.py) and what an account to confirm rests on (claim_confirm.py). Every check has an
answer it refuses and the nearest one it lets through. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit import claim_terms
from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from tests.test_claim_search_checks import CHOSEN, NOOR, OTTO, Phone, part, used

BUYER, CARRIER = "+16465550144", "+16465550155"
NO_ONE = "not from them"  # it went to the very person who is said to have sent it
WHEN = "is not of"
ORDER = (
    "do not stand as",
    "came after it",
    "in that order",
    "written before",
)  # whichever check says it first


def _says(got: str, why: str | tuple[str, ...]) -> bool:
    return any(w in got for w in ((why,) if isinstance(why, str) else why))


def _phone(**kw: str) -> Phone:
    p = Phone(**kw)
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    for app in ("SMS", "Phone", "Line"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    return p


def _check(p: Phone, claim: str, *parts: dict, document: str | None = None) -> str:
    check = AnswerCheck(p.conn)
    check.who.document = document
    answer = ClaimAnswer.model_validate({"parts": list(parts)})
    return " / ".join(check.problems(claim, answer))


def _cited(p: Phone, ids: tuple[str, ...]) -> list[tuple[str, str]]:
    row = "SELECT body FROM messages WHERE id = ?"
    return [(i, (p.conn.execute(row, (i,)).fetchone() or ("",))[0]) for i in ids]


def _shown(p: Phone, claim: str, *ids: str, document: str | None = None, **kw: object) -> str:
    return _check(p, claim, part(claim, "shown", *_cited(p, ids), **kw), document=document)


# ---------------------------------------------------------------- one record for one statement


def _lamp(p: Phone) -> tuple[str, str]:
    """She asks, he answers."""
    return (
        p.message("03-04 10:00", "is the lamp done", out=True),
        p.message("03-04 10:05", "ya come by"),
    )


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ('QUILL wrote "is the lamp done" and ADEYEMI wrote "ya come by."', ""),
        ('ADEYEMI wrote "is the lamp done" and QUILL wrote "ya come by."', NO_ONE),
        ('QUILL wrote "is the lamp done" at 10:00 a.m. and ADEYEMI wrote "ya come by" at 10:05'
         " a.m.", ""),
        ('QUILL wrote "is the lamp done" at 10:05 a.m. and ADEYEMI wrote "ya come by" at 10:00'
         " a.m.", WHEN),
        ('QUILL asked "is the lamp done," and ADEYEMI replied "ya come by."', ""),
        ('ADEYEMI wrote "ya come by," and QUILL replied "is the lamp done."', ORDER),
        ('QUILL wrote "is the lamp done" after ADEYEMI wrote "ya come by."', ORDER),
        ('QUILL wrote "is the lamp done" before ADEYEMI wrote "ya come by."', ""),
        ('ADEYEMI wrote "ya come by." QUILL then wrote "is the lamp done."', ORDER),
        ('QUILL wrote "is the lamp done." Minutes after that text, ADEYEMI wrote "ya come by."',
         ""),
        ('ADEYEMI wrote "ya come by." Minutes after that text, QUILL wrote "is the lamp done."',
         ORDER),
    ],
)  # fmt: skip
def test_the_words_the_time_and_who_come_from_one_message(claim: str, why: str | tuple[str, ...]):
    p = _phone()
    got = _shown(p, claim, *_lamp(p))
    assert _says(got, why) if why else got == ""


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("QUILL called ADEYEMI at 7:40 p.m. and ADEYEMI called QUILL at 7:45 p.m.", ""),
        ("ADEYEMI called QUILL at 7:40 p.m. and QUILL called ADEYEMI at 7:45 p.m.", NO_ONE),
        ("QUILL called ADEYEMI for one minute. ADEYEMI then called QUILL for ten minutes.", ""),
        ("QUILL called ADEYEMI for ten minutes. ADEYEMI then called QUILL for one minute.", NO_ONE),
        ("ADEYEMI called QUILL. QUILL then called ADEYEMI.", ORDER),
        ("On March 4, 2026, before ADEYEMI called QUILL, QUILL called ADEYEMI.", ""),
        ("On March 4, 2026, before QUILL called ADEYEMI, ADEYEMI called QUILL.", ORDER),
        ("There were two calls: the first lasted one minute, the second ten minutes.", ""),
        ("The two had two calls on March 4, 2026, the first from QUILL and the second from"
         " ADEYEMI.", ""),
    ],
)  # fmt: skip
def test_the_side_the_hour_and_the_length_come_from_one_call(
    claim: str, why: str | tuple[str, ...]
):
    p = _phone()
    ids = p.call("03-04 19:40", 60), p.call("03-04 19:45", 600, way="incoming")
    got = _shown(p, claim, *ids)
    assert _says(got, why) if why else got == ""


def test_two_people_one_verb_names():
    p = _phone()
    noor, otto = p.call("03-04 14:02"), p.call("03-04 14:40", far=OTTO)
    right = "QUILL called ADEYEMI at 2:02 p.m. and LIND at 2:40 p.m."
    assert _shown(p, right, noor, otto) == ""
    # "again" is another call than the one before it
    claim = "QUILL called ADEYEMI at 2:02 p.m. and again at 2:40 p.m."
    assert _shown(p, claim, noor, p.call("03-04 14:40")) == ""


def test_the_same_holds_for_a_claim_cut_in_parts():
    p = _phone()
    asked, said = _lamp(p)
    who, words = "ADEYEMI wrote", ' "is the lamp done" and QUILL wrote "ya come by."'
    cited = _cited(p, (asked, said))
    assert _check(p, who + words, part(who, "shown", *cited), part(words, "shown", *cited)) != ""


def test_a_quote_of_the_other_side_is_read_only_where_it_is_plain():
    """Refused with name, verb and quote in one run; a wording it cannot place is let through."""
    p = _phone()
    asked, said = _lamp(p)
    for claim, passes in (
        ('ADEYEMI wrote "is the lamp done."', False),
        ('ADEYEMI answered QUILL\'s "is the lamp done" with "ya come by."', True),
        ('ADEYEMI reacted to "is the lamp done."', True),
        ('Then came the reply that ADEYEMI wrote, "ya come by."', True),
    ):
        assert (_shown(p, claim, asked, said) == "") is passes, claim
    # the answer says itself that it was not her
    who, rest = "ADEYEMI", ' wrote "is the lamp done."'
    cited = _cited(p, (asked,))
    got = _check(p, who + rest, part(who, "differs", *cited), part(rest, "shown", *cited))
    assert NO_ONE not in got


# ---------------------------------------------------------------- an answer, and both ways


def test_an_answer_stands_after_what_it_answers():
    p = _phone()
    a = p.message("03-04 10:00", "is the lamp done", out=True)
    p.message("03-04 10:02", "no")
    p.message("03-04 10:03", "want to see it", out=True)
    b = p.message("03-04 10:05", "ya come by")
    claim = 'QUILL asked "is the lamp done," and ADEYEMI replied "ya come by."'
    assert _shown(p, claim, a, b) == ""  # what stands between them does not make it untrue


def test_exchanged_is_not_contradicted_by_one_message():
    p = _phone()
    a, b = _lamp(p)
    claim = "QUILL and ADEYEMI exchanged text messages."
    assert _shown(p, claim, a, b) == ""
    assert _shown(p, claim, a, searches=[used(p, "messages", **{"with": NOOR})]) == ""
    claim = "QUILL and ADEYEMI texted each other."
    assert _shown(p, claim, a, b) == ""


# ---------------------------------------------------------------- a cut quote


@pytest.mark.parametrize(
    ("body", "claim", "refused"),
    [
        ("who got the van?", 'ADEYEMI wrote "got the van."', True),
        ("who got the van?", 'ADEYEMI asked who "got the van."', False),
        ("u got the van?", 'ADEYEMI told QUILL "got the van."', True),
        ("i doubt he was there", 'ADEYEMI wrote "he was there."', True),
        ("i didnt take the money", 'ADEYEMI wrote "take the money."', True),
        ("i didnt take the money", 'ADEYEMI denied that he did "take the money."', False),
        ("she got the van. who drove?", 'ADEYEMI wrote "got the van."', False),
        ("ok got the van, u coming?", 'ADEYEMI wrote "got the van."', False),
        ("the van is at the unit", 'ADEYEMI wrote that the van was "at the unit."', False),
        ("got the van?", 'ADEYEMI wrote "got the van."', False),  # nothing was left out
    ],
)
def test_a_quote_cut_so_that_its_sense_turns_is_open(body: str, claim: str, refused: bool):
    p = _phone()
    m = p.message("03-04 10:00", body)
    assert ("is cut from a sentence" in _shown(p, claim, m)) is refused
    assert refused or _shown(p, claim, m) == ""


# ---------------------------------------------------------------- time without contact


def _apart(**kw: str) -> tuple[Phone, str, str]:
    p = _phone(**kw)
    p.message("03-01 09:00", "hi", far=OTTO)
    p.call("03-01 09:30", far=OTTO)
    a, b = p.message("03-06 10:00", "ok", out=True), p.message("03-16 10:00", "back now")
    p.message("04-01 09:00", "hi", far=OTTO)
    p.call("04-01 09:30", far=OTTO)
    return p, a, b


@pytest.mark.parametrize(
    "claim",
    [
        "QUILL and ADEYEMI were next in contact on March 16, 2026.",
        "QUILL and ADEYEMI were not next in contact until March 16, 2026.",
        "Ten days passed before QUILL heard from ADEYEMI, on March 16, 2026.",
        "A gap of ten days in contact between QUILL and ADEYEMI followed.",
    ],
)
def test_what_lies_between_two_records_is_looked_at_by_code(claim: str):
    p, a, b = _apart()
    assert _shown(p, claim, a, b) == ""
    assert "no two records it cites stand on both sides" in _shown(p, claim, b)
    p.message("03-09 10:00", "hi", far=OTTO)  # with somebody else
    assert _shown(p, claim, a, b) == ""
    c = p.call("03-10 10:00", app="Line")  # in another app
    assert f"these files hold one between {a} and {b}: {c}" in _shown(p, claim, a, b)
    p, a, b = _apart(fidelity=CHOSEN)
    assert "may not hold all that lies between" in _shown(p, claim, a, b)


def test_a_gap_is_as_long_as_the_claim_says():
    p, a, b = _apart()
    claim = "Five days passed before QUILL heard from ADEYEMI."
    assert "as far apart as it says" in _shown(p, claim, a, b)
    # "to write back" answers the other one
    assert _shown(p, "It took ADEYEMI ten days to write back to QUILL.", a, b) == ""
    p = _phone()
    a, b = p.message("03-06 10:00", "ok"), p.message("03-16 10:00", "back now")
    assert _shown(p, "It took ADEYEMI ten days to write back to QUILL.", a, b) != ""


def test_the_next_call_looks_at_calls_alone():
    p, *_ = _apart()
    a, b = p.call("03-07 10:00"), p.call("03-17 10:00")  # his text of March 16 lies between
    claim = "The next call between QUILL and ADEYEMI was on March 17, 2026."
    assert _shown(p, claim, a, b) == ""
    p.call("03-08 10:00")
    assert "these files hold one between" in _shown(p, claim, a, b)


# ---------------------------------------------------------------- the document's own names

DOCUMENT = (
    "SUBJECT-1 is Vera QUILL. SUBJECT-2 is Noor ADEYEMI. CW-1 used the number (646) 555-0155. The"
    " BUYER used the number (646) 555-0144. SUBJECT-3 is Rosa HALE, who used (646) 555-0166."
)
HALE = "+16465550166"


@pytest.mark.parametrize(
    ("text", "label", "given"),
    [
        (DOCUMENT, "CW-1", ["(646) 555-0155"]),
        (DOCUMENT, "BUYER", ["(646) 555-0144"]),
        (DOCUMENT, "SUBJECT-2", ["Noor ADEYEMI"]),
        ("CW-1 used 646-555-0155 and the BUYER met him.", "BUYER", []),
        ("CW-1 used 646-555-0155 and the BUYER used 646-555-0144.", "BUYER", ["646-555-0144"]),
        ('The user of 646-555-0144 (the "BUYER") told CW-1 to come.', "BUYER", ["646-555-0144"]),
        ('The user of 646-555-0144 (the "BUYER") told CW-1 to come.', "CW-1", []),
        ("The number 646-555-0155 was used by CW-1.", "CW-1", ["646-555-0155"]),
        ("CW-1 called 646-555-0144.", "CW-1", []),
        ("CW-1 used 646-555-0155 and later 646-555-0199.", "CW-1",
         ["646-555-0155", "646-555-0199"]),
        ("CW-1 came by. The number 646-555-0155 was busy.", "CW-1", []),
    ],
)  # fmt: skip
def test_a_name_is_given_what_its_own_sentence_sets_it_to(text: str, label: str, given: list[str]):
    assert claim_terms.given(text, label, {"noor adeyemi", "adeyemi", "quill"}) == given


def test_a_name_of_the_document_reaches_a_record_through_its_own_number():
    p = _phone()
    c = p.call("03-04 10:00", far=BUYER)
    of = {"document": DOCUMENT}
    says = "The document says the BUYER used 646-555-0144."
    assert "no expert tied it" in _shown(p, "QUILL called the BUYER.", c, why=says, **of)
    assert _shown(p, "QUILL called (646) 555-0144.", c, **of) == ""
    # the refusal asks for the very sentence that lacks
    got = _shown(p, "QUILL called the BUYER.", c, **of)
    assert "say in the reason that the document says BUYER used (646) 555-0144" in got
    # another name's number, whatever the reason says
    wrong = "The document says CW-1 used 646-555-0144."
    got = _shown(p, "QUILL called CW-1.", c, why=wrong, **of)
    assert "the document says CW-1 used (646) 555-0155" in got


def test_two_names_mapped_in_one_sentence_of_the_reason():
    p = _phone()
    c = p.call("03-04 10:00")
    why = "The document says SUBJECT-1 is QUILL and SUBJECT-2 is ADEYEMI."
    got = _shown(p, "SUBJECT-1 called SUBJECT-2.", c, why=why, document=DOCUMENT)
    assert "no expert tied it" in got
    got = _shown(p, "SUBJECT-1 called SUBJECT-2.", c, document=DOCUMENT)
    assert "SUBJECT-1 is Vera QUILL and SUBJECT-2 is Noor ADEYEMI" in got


def test_the_number_of_a_named_suspect_waits_for_an_expert():
    p = _phone()
    c = p.call("03-04 10:00", far=HALE)
    claim, who = "QUILL called SUBJECT-3.", "SUBJECT-3."
    why = "The document says SUBJECT-3 used 646-555-0166."
    got = _shown(p, claim, c, why=why, document=DOCUMENT)
    assert "only what the document says" in got and "'confirm'" in got
    ask = {"account": f"Phone {HALE}", "person": "SUBJECT-3", "because": why}
    rest = part(claim.removesuffix(who), "shown", c)
    asked = part(who, "confirm", c, confirm=ask)
    assert _check(p, claim, rest, asked, document=DOCUMENT) == ""


# ---------------------------------------------------------------- an account to confirm


def _asked(p: Phone, person: str, because: str, *ids: str, document: str | None = None) -> str:
    claim = f"{person} called QUILL."
    ask = {"account": f"Phone {BUYER}", "person": person, "because": because}
    return _check(p, claim, part(claim, "confirm", *ids, confirm=ask), document=document)


def test_an_account_to_confirm_rests_on_something_that_points_to_the_person():
    p = _phone()
    p.person("rosa", "Rosalind Hale")
    c = p.call("03-04 10:00", way="incoming", far=BUYER)
    nothing = "nothing it cites points to 'HALE'"
    assert nothing in _asked(p, "HALE", "the call came that morning", c)
    m = p.message("03-04 09:00", "new number, its rosa", far=BUYER)
    assert _asked(p, "HALE", f"the number wrote its rosa ({m})", c) == ""
    p.conn.execute(
        "INSERT INTO contacts VALUES ('contact:p1:9', 'p1', 'k9', 'dev:p1', 'Uncle Bo', ?)",
        (BUYER,),
    )
    # a saved name of somebody else alone points away
    assert nothing in _asked(p, "HALE", "saved as Uncle Bo (contact:p1:9)", c)
    says = "HALE used the number (646) 555-0144."
    assert _asked(p, "HALE", "the document says HALE used it", c, document=says) == ""
    assert nothing in _asked(p, "HALE", "the document says so", c, document="HALE lives there.")


def test_a_saved_name_is_the_one_the_contact_has():
    p = _phone()
    said = "The number (646) 555-0122 was saved in the phone as "
    for claim, why in (
        (f'{said}"Noor."', ""),
        (
            f'{said}"Otto Lind."',
            "is not the name the records it cites give",
        ),  # somebody the case knows
        (f"{said}Uncle Bo.", "no contact entry cited here holds that number under that name"),
    ):
        got = p.refused(claim, part(claim, "shown", "contact:p1:0"))
        assert why in got if why else got == ""


# ---------------------------------------------------------------- a record of another day


def test_a_call_of_another_day_does_not_differ_unless_it_is_the_one_meant():
    p = _phone()
    c = p.call("03-04 10:00", 247)
    for claim, refused in (
        ("QUILL called ADEYEMI on March 5, 2026.", True),
        ("QUILL called ADEYEMI at 3:00 p.m. on March 5, 2026.", True),
        ("QUILL called ADEYEMI at 10:00 a.m. on March 5, 2026.", False),
        ("QUILL called ADEYEMI for 247 seconds on March 5, 2026.", False),
    ):
        got = p.refused(claim, part(claim, "differs", c))
        assert ("stands on another day" in got) is refused, claim


@pytest.mark.parametrize(
    ("day", "text", "refused"),
    [("differs", "differs", True), ("differs", "shown", False), ("differs", "open", False)],
)
def test_a_message_of_another_day_and_other_words_is_not_the_one_meant(day, text, refused):
    p = _phone()
    m = p.message("03-04 10:00", "the van is packed")
    when, said = "On March 5, 2026, ADEYEMI texted QUILL", "that the boat was sold."
    got = p.refused(f"{when} {said}", part(when, day, (m, "the van is packed")),
                    part(said, text, (m, "the van is packed")))  # fmt: skip
    assert ("stands on another day" in got) is refused, got


@pytest.mark.parametrize(
    ("second", "earlier", "right"),
    [
        ("Another missed call was logged at 9:40 a.m.", True, True),
        ("Another missed call was logged at 9:40 a.m.", False, False),
        ("Another missed call from LIND came at 9:40 a.m.", True, False),  # his first
    ],
)
def test_another_call_that_names_nobody(second: str, earlier: bool, right: bool):
    p = _phone()
    a = p.call("03-04 09:00", 0, way="missed")
    b = p.call("03-04 09:40", 0, way="missed", far=OTTO)
    first = "On March 4, 2026, QUILL's phone logged a missed call at 9:00 a.m."
    told = [part(first, "shown", a)] if earlier else []
    got = p.refused(f"{first} {second}", *told, part(second, "shown", b))
    assert (got == "") is right, got


def test_a_reply_stands_after_the_message_at_the_clock_time():
    p = _phone()
    ask = p.message("03-04 11:00", "can i have the truck")
    p.message("03-04 11:01", "please")
    sold = p.message("03-04 14:30", "i sold it", out=True)
    a = "At 11:00 a.m. on March 4, 2026, ADEYEMI asked QUILL for the truck,"
    b = "to which QUILL replied that she had sold it."
    got = p.refused(f"{a} {b}", part(a, "shown", (ask, "can i have the truck")),
                    part(b, "shown", (sold, "i sold it")))  # fmt: skip
    assert got == ""
    alone = "At 11:00 a.m. on March 4, 2026, QUILL wrote that she had sold it."
    assert p.refused(alone, part(alone, "shown", (sold, "i sold it")))


@pytest.mark.parametrize(
    ("after", "right"),
    [
        ("nine minutes after her first message", True),
        ("forty minutes after her first message", False),
        ("nine minutes after her first message of the month", False),
    ],
)
def test_a_time_counted_from_a_first_that_was_told(after: str, right: bool):
    p = _phone()
    one = p.message("03-04 10:00", "the van is packed")
    two = p.message("03-04 10:09", "come and get it")
    a = "On March 4, 2026, ADEYEMI texted QUILL that the van was packed."
    b = f"ADEYEMI wrote again {after}."
    told, then = (one, "the van is packed"), (two, "come and get it")
    got = p.refused(f"{a} {b}", part(a, "shown", told), part(b, "shown", told, then))
    assert (got == "") is right, got

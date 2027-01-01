"""How often, how long and how far apart: a count after any word before it, of a pair, of somebody
only the document names, on every day of a period, and in other words than "five calls"; and the
time and the length of one call. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from tests.test_claim_search_checks import HOME, NOOR, NOW, OTTO, VERA, Phone, part, used

ALL = "from March 4 through March 8, 2026"
THREE = "from March 4 through March 6, 2026"
WEEK = {"after": "2026-03-04", "before": "2026-03-08"}
CHAT = "16465550122@s.whatsapp.net"
SOURCE = "+13125550199"
DOCUMENT = "CW-1 used telephone number (312) 555-0199 to contact QUILL."


def _phone() -> Phone:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    p.account(NOOR, tie="noor")
    p.account(OTTO, tie="otto")
    p.account(CHAT, "WhatsApp", tie="noor")
    return p


def _calls(p: Phone, *when: str, **kw: str) -> list[str]:
    return [p.call(f"03-0{w}", **kw) for w in when]


def _second_phone(p: Phone, *calls: tuple[str, str, str]) -> None:
    """Lind's own phone, with calls (when, way, far side)."""
    c = p.conn
    c.execute(
        "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
        " imported_at_utc) VALUES ('p2', 'axiom', 'full_extraction', 'logical', 'p2.xlsx', 'y', ?)",
        (NOW,),
    )
    c.execute(
        "INSERT INTO devices (id, source_id, locator, label, timezone)"
        " VALUES ('dev:p2', 'p2', 'd', 'Phone 2', ?)",
        (HOME,),
    )
    c.execute(
        "INSERT INTO stipulations VALUES ('stip:2', 'device_owner', 'dev:p2', 'person:otto',"
        " 's', 'confirmed', 'expert:T', ?)",
        (NOW,),
    )
    for number, who in ((VERA, "vera"), (NOOR, "noor"), (OTTO, "otto")):
        c.execute(
            "INSERT INTO accounts (id, source_id, locator, device_id, app, identifier)"
            " VALUES (?, 'p2', ?, ?, 'Phone', ?)",
            (f"2:{number}", f"2:{number}", "dev:p2" if number == OTTO else None, number),
        )
        c.execute(
            "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 'b',"
            " 'expert:T', ?)",
            (f"link:2:{number}", f"2:{number}", f"person:{who}", NOW),
        )
    for n, (when, way, far) in enumerate(calls, 1):
        a, b = (OTTO, far) if way == "outgoing" else (far, OTTO)
        c.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s)"
            " VALUES (?, 'p2', ?, 'dev:p2', 'Phone', ?, ?, ?, ?, 50)",
            (f"call:p2:{n}", str(n), f"2:{a}", f"2:{b}", way, p._utc(f"03-0{when}")),
        )


def _says(p: Phone, claim: str, ids: list[str], *searches: dict, finding: str = "shown",
          document: str | None = None, why: str = "See the record.") -> str:  # fmt: skip
    check = AnswerCheck(p.conn)
    check.who.document = document
    one = part(claim, finding, *ids, searches=list(searches), why=why)
    return " / ".join(check.problems(claim, ClaimAnswer.model_validate({"parts": [one]})))


# ---------------------------------------------------------------- the word before a number


@pytest.mark.parametrize("called", [
    "called ADEYEMI's phone {} times", "called ADEYEMI's cellular telephone {} times",
    "called ADEYEMI's account {} separate times", "placed to ADEYEMI's phone {} calls",
])  # fmt: skip
@pytest.mark.parametrize(("n", "right"), [("four", True), ("nineteen", False), ("a dozen", False)])
def test_a_word_before_the_number_hides_no_count(called: str, n: str, right: bool):
    if n == "a dozen" and "calls" in called:
        n = "ten"
    p = _phone()
    ids = _calls(p, "4 10:00", "5 10:00", "6 11:00", "7 11:00")
    got = _says(p, f"QUILL {called.format(n)} {ALL}.", ids, used(p, "calls", to=NOOR, **WEEK))
    assert ("claim counts" in got) != right and bool(got) != right


@pytest.mark.parametrize(("n", "right"), [("four", True), ("sixteen", False)])
def test_each_other_is_no_name_of_a_number(n: str, right: bool):
    p = _phone()
    ids = _calls(p, "4 10:00", "5 10:00") + _calls(p, "6 11:00", "7 11:00", way="incoming")
    search = used(p, "calls", **{"with": NOOR}, **WEEK)
    got = _says(p, f"QUILL and ADEYEMI called each other {n} times {ALL}.", ids, search)
    assert bool(got) != right


@pytest.mark.parametrize("many", ["one hundred times", "a hundred times", "nineteen or so times"])
def test_a_count_that_is_not_read_leaves_the_part_open(many: str):
    p = _phone()
    ids = _calls(p, "4 10:00", "5 10:00")
    got = _says(p, f"QUILL called ADEYEMI {many} {ALL}.", ids, used(p, "calls", to=NOOR, **WEEK))
    assert "in a form that code does not read" in got


@pytest.mark.parametrize(("claim", "right"), [
    ("QUILL called ADEYEMI thrice {}.", True),
    ("QUILL's calls to ADEYEMI {} numbered three.", True),
    ("QUILL's calls to ADEYEMI {} numbered nine.", False),
    ("QUILL's calls to ADEYEMI {} came to five.", False),
    ("The number of calls from QUILL to ADEYEMI {} was three.", True),
    ("The number of calls from QUILL to ADEYEMI {} was seven.", False),
    ("QUILL's third call to ADEYEMI {} was on March 6.", True),
    ("QUILL's fourth call to ADEYEMI {} was on March 6.", False),
])  # fmt: skip
def test_a_count_in_other_words(claim: str, right: bool):
    p = _phone()
    ids = _calls(p, "4 10:00", "5 10:00", "6 11:00")
    got = _says(p, claim.format(ALL), ids, used(p, "calls", to=NOOR, **WEEK))
    assert bool(got) != right


@pytest.mark.parametrize(
    "words", ["ADEYEMI placed the other {}.", "ADEYEMI placed the remaining {}."]
)
@pytest.mark.parametrize(("n", "right"), [("two", True), ("three", False)])
def test_the_other_ones_are_counted(words: str, n: str, right: bool):
    p = _phone()
    went, came = _calls(p, "4 10:00", "5 10:00"), _calls(p, "6 11:00", "7 11:00", way="incoming")
    first = "From March 4 through March 8, 2026, there were four calls between QUILL and ADEYEMI."
    mine, theirs = "QUILL placed two of them,", "and " + words.format(n)
    got = p.refused(
        f"{first} {mine} {theirs}",
        part(first, "shown", *went, *came, searches=[used(p, "calls", **{"with": NOOR}, **WEEK)]),
        part(mine, "shown", *went, searches=[used(p, "calls", to=NOOR, **WEEK)]),
        part(theirs, "shown", *came, searches=[used(p, "calls", **{"from": NOOR}, **WEEK)]),
    )
    assert bool(got) != right


# ---------------------------------------------------------------- whose records are counted


@pytest.mark.parametrize("claim", [
    "There were {} calls between QUILL and ADEYEMI", "QUILL and ADEYEMI exchanged {} calls",
    "QUILL and ADEYEMI had {} calls", "QUILL and ADEYEMI were in contact by phone {} times",
])  # fmt: skip
def test_a_third_phone_adds_nothing_to_a_count_between_two(claim: str):
    p = _phone()
    ids = _calls(p, "4 10:00", "5 10:00", "6 10:00") + _calls(p, "4 12:00", way="incoming")
    _second_phone(p, ("4 15:00", "outgoing", VERA), ("5 15:00", "incoming", NOOR))
    search = used(p, "calls", phone="p1", **{"with": NOOR}, **WEEK)
    assert _says(p, f"{claim.format('four')} {ALL}.", ids, search) == ""
    assert _says(p, f"{claim.format('six')} {ALL}.", ids, search)
    assert _says(p, f"{claim.format('four')} {ALL}.", ids, search, finding="differs")


@pytest.mark.parametrize(("claim", "right"), [
    ('QUILL texted ADEYEMI "pick up" and called ADEYEMI {}', {"twice"}),
    ("QUILL texted and called ADEYEMI {}", {"four times"}),
    ("QUILL texted and called ADEYEMI {} each", {"twice"}),
])  # fmt: skip
def test_texts_are_no_calls_when_a_sentence_has_both_verbs(claim: str, right: set[str]):
    p = _phone()
    calls = _calls(p, "4 10:00", "6 11:00")
    texts = [p.message(f"03-0{w}", "pick up", out=True) for w in ("4 10:05", "6 11:05")]
    searches = [used(p, k, to=NOOR, **WEEK) for k in ("calls", "messages")]
    for n in ("twice", "four times"):
        said = f"From March 4 through March 8, 2026, {claim.format(n)}."
        one = part(said, "shown", *calls, *((t, "pick up") for t in texts), searches=searches)
        assert bool(p.refused(said, one)) != (n in right)


@pytest.mark.parametrize("claim", [
    "QUILL and CW-1 had {} calls", "QUILL placed {} calls to CW-1",
    "There were {} calls between QUILL and CW-1",
])  # fmt: skip
def test_a_name_of_the_documents_counts_by_the_number_it_gives(claim: str):
    p = _phone()
    theirs = _calls(p, "4 10:00", "5 10:00", "6 10:00", far=SOURCE)
    every = [*theirs, *_calls(p, "7 11:00", "7 12:00")]
    why = "The document says CW-1 used (312) 555-0199."
    wide, search = used(p, "calls", **WEEK), used(p, "calls", **{"with": SOURCE}, **WEEK)
    three, five = (f"{claim.format(n)} {ALL}." for n in ("three", "five"))
    # a number's label in the document is no expert's word on whose the number is
    got = _says(p, three, theirs, search, document=DOCUMENT, why=why)
    assert "no expert tied it" in got
    assert _says(p, three.replace("CW-1", SOURCE), theirs, search) == ""
    assert _says(p, five, theirs, wide, document=DOCUMENT, why=why)
    assert _says(p, three, theirs, search, document=DOCUMENT, why=why, finding="differs")
    got = _says(p, five.replace("CW-1", "CW-2"), every, wide, document="CW-2 met QUILL.")
    assert got  # nobody knows who CW-2 is, and the records are with two people


# ---------------------------------------------------------------- so many a day


@pytest.mark.parametrize(("claim", "right"), [
    (f"QUILL called ADEYEMI twice a day {THREE}.", True),
    (f"QUILL called ADEYEMI twice a day {ALL}.", False),
    (f"QUILL called ADEYEMI once a day {THREE}.", False),
    (f"QUILL called ADEYEMI at least once a day {THREE}.", True),
    (f"QUILL called ADEYEMI at least once a day {ALL}.", False),
    (f"QUILL called ADEYEMI six times per day {THREE}.", False),
    (f"QUILL placed two calls a day to ADEYEMI {THREE}.", True),
    (f"QUILL placed six calls a day to ADEYEMI {THREE}.", False),
    (f"On each day {THREE}, QUILL called ADEYEMI.", True),
    (f"On each day {ALL}, QUILL called ADEYEMI.", False),
    (f"QUILL called ADEYEMI every day {THREE}.", True),
    (f"QUILL called ADEYEMI every day {ALL}.", False),
    (f"QUILL called ADEYEMI each morning {THREE}.", True),
    (f"Each evening {ALL}, QUILL called ADEYEMI.", False),
    (f"Day after day {ALL}, QUILL called ADEYEMI.", False),
    (f"QUILL called ADEYEMI three times a week {ALL}.", False),
])  # fmt: skip
def test_every_day_of_the_period_has_as_many(claim: str, right: bool):
    p = _phone()
    ids = _calls(p, *(f"{d} {h}:00" for d in (4, 5, 6) for h in (10, 18)))
    _calls(p, "7 10:00")
    days = WEEK | ({"before": "2026-03-06"} if THREE in claim else {})
    assert bool(_says(p, claim, ids, used(p, "calls", to=NOOR, **days))) != right


# ---------------------------------------------------------------- one call or two


@pytest.mark.parametrize(("start", "right"), [("10:01:31", "once"), ("10:04:31", "twice")])
def test_a_call_in_the_log_and_its_end_in_an_app_may_be_one(start: str, right: str):
    p = _phone()
    ids = [p.call("03-04 10:00:00", 90), p.call(f"03-04 {start}", 90, app="WhatsApp", far=CHAT)]
    search = used(p, "calls", after="2026-03-04", before="2026-03-04")
    assert _says(p, f"QUILL called ADEYEMI {right} on March 4, 2026.", ids, search) == ""
    if right == "once":
        assert _says(p, "QUILL called ADEYEMI twice on March 4, 2026.", ids, search)


@pytest.mark.parametrize(("said", "right"), [
    ("at 1:00 p.m. on March 4, 2026, and the call ran 65 seconds.", False),
    ("at 1:02 p.m. on March 4, 2026, and the call ran 65 seconds.", True),
    ("at 1:00 p.m. on March 4, 2026, for 65 seconds.", False),
])  # fmt: skip
def test_the_time_and_the_length_are_those_of_one_call(said: str, right: bool):
    p = _phone()
    ids = [p.call("03-04 13:00", 0), p.call("03-04 13:02", 65)]
    got = _says(p, f"QUILL called ADEYEMI {said}", ids[1:] if right else ids)
    assert (got == "") if right else ("those of one record" in got)


# ---------------------------------------------------------------- what does not differ


@pytest.mark.parametrize(("words", "so"), [
    ("for a little more than ten minutes.", True), ("for a bit more than ten minutes.", True),
    ("for a little more than fifteen minutes.", False), ("for more than twelve minutes.", False),
])  # fmt: skip
def test_a_length_that_fits_does_not_differ(words: str, so: bool):
    p = _phone()
    call = p.call("03-04 10:00", 612)
    first = "At 10:00 a.m. on March 4, 2026, QUILL called ADEYEMI"
    got = p.refused(f"{first} {words}", part(first, "shown", call), part(words, "differs", call))
    assert bool(got) == so


@pytest.mark.parametrize(("day", "so"), [("Wednesday", True), ("Tuesday", False)])
def test_a_right_weekday_does_not_differ(day: str, so: bool):
    p = _phone()
    call, rest = p.call("03-04 10:00"), "March 4, 2026, QUILL called ADEYEMI."
    got = p.refused(
        f"On {day}, {rest}", part(f"On {day},", "differs", call), part(rest, "shown", call)
    )
    assert bool(got) == so


@pytest.mark.parametrize(("words", "so"), [
    ("which lasted a combined thirteen and a half minutes.", True),
    ("totaling 813 seconds.", True), ("which lasted a combined twenty minutes.", False),
])  # fmt: skip
def test_a_right_sum_does_not_differ(words: str, so: bool):
    p = _phone()
    ids = [p.call(f"03-0{d} 10:00", s) for d, s in ((4, 130), (5, 83), (6, 600))]
    search = used(p, "calls", app="Phone", to=NOOR, **WEEK)
    first = f"QUILL placed three calls to ADEYEMI {ALL},"
    parts = [part(first, "shown", *ids, searches=[search])]
    shown, differs = (
        p.refused(f"{first} {words}", *parts, part(words, f, *ids, searches=[search]))
        for f in ("shown", "differs")
    )
    assert (shown == "") == so and (differs == "") != so


@pytest.mark.parametrize(("minutes", "right"), [("thirteen and a half", True), ("twenty", False)])
def test_a_sum_may_be_told_ahead(minutes: str, right: bool):
    p = _phone()
    ids = [p.call(f"03-0{d} 10:00", s) for d, s in ((4, 130), (5, 83), (6, 600))]
    claim = f"Taken together, QUILL's three calls to ADEYEMI {ALL}, lasted {minutes} minutes."
    got = _says(p, claim, ids, used(p, "calls", app="Phone", **{"with": NOOR}, **WEEK))
    assert bool(got) != right


# ---------------------------------------------------------------- the time between two records


@pytest.mark.parametrize(("later", "right"), [
    ("exactly two minutes later", True), ("exactly three minutes later", False),
    ("three minutes later", False), ("two minutes later", True),
    ("about three minutes later", True),
])  # fmt: skip
def test_a_reply_so_many_minutes_later(later: str, right: bool):
    p = _phone()
    a, b = (
        p.message("03-04 17:41", "leaving now", out=True),
        p.message("03-04 17:43", "ok blue one"),
    )
    first = 'At 5:41 p.m. on March 4, 2026, QUILL texted ADEYEMI that she was "leaving now."'
    then = f'ADEYEMI replied {later}, "ok blue one."'
    got = p.refused(
        f"{first} {then}",
        part(first, "shown", (a, "leaving now")),
        part(then, "shown", (a, "leaving now"), (b, "ok blue one")),
    )
    assert bool(got) != right


@pytest.mark.parametrize(
    ("on", "right"), [("nine minutes on", False), ("fourteen minutes on", True)]
)
def test_so_many_minutes_on_is_a_time_between(on: str, right: bool):
    p = _phone()
    ids = [p.call("03-04 22:00", 30, far=OTTO), p.call("03-04 22:14", 60, way="incoming")]
    claim = f"On March 4, 2026, QUILL called LIND and, {on}, received a call from ADEYEMI."
    assert bool(_says(p, claim, ids)) != right


@pytest.mark.parametrize(("times", "right"), [
    ("at 1:45 p.m. and 1:50 p.m., respectively.", True),
    ("at 1:50 p.m. and 1:45 p.m., respectively.", False),
])  # fmt: skip
def test_two_days_and_two_times_go_together_in_turn(times: str, right: bool):
    p = _phone()
    ids = _calls(p, "4 13:45", "5 13:50")
    first = "QUILL called ADEYEMI on March 4 and again on March 5, 2026,"
    got = p.refused(f"{first} {times}", part(first, "shown", *ids), part(times, "shown", *ids))
    assert bool(got) != right


@pytest.mark.parametrize(("long", "right"), [
    ("61 seconds and five minutes", True), ("five minutes and 61 seconds", False),
])  # fmt: skip
def test_two_lengths_in_turn_may_have_two_units(long: str, right: bool):
    p = _phone()
    ids = [p.call("03-04 13:00", 61), p.call("03-04 13:20", 300)]
    first = "On March 4, 2026, QUILL called ADEYEMI at 1:00 p.m. and 1:20 p.m., for"
    claim = f"{first} {long}, respectively."
    assert bool(_says(p, claim, ids)) != right


@pytest.mark.parametrize(("n", "right"), [("one", False), ("two", True)])
def test_a_length_beside_a_count_is_no_part_of_it(n: str, right: bool):
    p = _phone()
    ids = [p.call("03-04 13:00", 300), p.call("03-04 15:20", 300)]
    claim = f"On March 4, 2026, QUILL placed {n} five-minute call{'s' * right} to ADEYEMI."
    search = used(p, "calls", to=NOOR, after="2026-03-04", before="2026-03-04")
    assert bool(_says(p, claim, ids, search)) != right


@pytest.mark.parametrize(("n", "right"), [("three", True), ("five", False)])
def test_calls_that_add_up_to_a_number_are_counted(n: str, right: bool):
    p = _phone()
    ids = _calls(p, "4 10:00", "5 10:00", "6 11:00")
    claim = f"The calls QUILL made to ADEYEMI {ALL} added up to {n}."
    assert bool(_says(p, claim, ids, used(p, "calls", to=NOOR, **WEEK))) != right


def test_a_call_that_two_phones_hold_went_one_way():
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    p.account(OTTO, "Phone", tie="otto")
    p.account(NOOR, "Phone", tie="noor")
    ids = [p.call(f"03-04 1{h}:00", 50, far=OTTO) for h in range(2)]
    _second_phone(p, ("4 10:00", "incoming", VERA), ("4 11:00", "incoming", VERA))
    claim = "On March 4, 2026, QUILL called LIND two times."
    search = used(p, "calls", **{"with": "LIND"}, after="2026-03-04", before="2026-03-04")
    assert _says(p, claim, [ids[0], "call:p2:2"], search) == ""

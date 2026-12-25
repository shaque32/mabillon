"""Right answers that code used to refuse because it misread plain English or the records, each
beside its nearest wrong neighbour, which code must still refuse. Every name, number and text is
made up."""

from __future__ import annotations

import pytest

from core.audit.claim_answer import AnswerCheck
from core.audit.claim_search import ClaimAnswer, problems
from tests.test_claim_search_checks import NOOR, OTTO, Phone, part, used
from tests.test_claim_search_counts import _phone, _says

DAY = {"after": "2026-03-04", "before": "2026-03-04"}


def _whole_app(p: Phone, search: str, **more: str) -> dict:
    return used(p, search, app="SMS" if search == "messages" else "Phone", **DAY, **more)


# ---------------------------------------------------------------- the first and last of a day


def _day_of_texts() -> tuple[Phone, list[str]]:
    p = _phone()
    times = ("09:00", "11:00", "14:00")
    p.message("03-01 09:00", "hello"), p.message("03-08 09:00", "hello")
    return p, [p.message(f"03-04 {t}", f"text {n}", out=True) for n, t in enumerate(times)]


@pytest.mark.parametrize(
    ("words", "n", "right"),
    [
        ("QUILL's first text message to ADEYEMI on March 4, 2026 left at 9:00 a.m.", 0, True),
        ("QUILL's last text message to ADEYEMI on March 4, 2026 left at 2:00 p.m.", 2, True),
        ("QUILL's last text message to ADEYEMI on March 4, 2026 left at 11:00 a.m.", 1, False),
        ("QUILL's first text message to ADEYEMI on March 4, 2026 left at 2:00 p.m.", 2, False),
        # of all there ever were, which one day's search does not show
        ("QUILL first texted ADEYEMI on March 4, 2026.", 0, False),
        ("QUILL's first text message to ADEYEMI was on March 4, 2026.", 0, False),
        ("QUILL sent her first text message to ADEYEMI on March 4, 2026.", 0, False),
    ],
)
def test_one_named_day_is_a_period_for_the_item_it_belongs_to(words: str, n: int, right: bool):
    p, ids = _day_of_texts()
    got = _says(p, words, ids[n], searches=[_whole_app(p, "messages")])
    assert (got == "") is right, got


def test_the_first_of_a_day_still_needs_the_search_and_the_full_file():
    p, ids = _day_of_texts()
    claim = "QUILL's first text message to ADEYEMI on March 4, 2026 left at 9:00 a.m."
    assert "speaks for more" in _says(p, claim, ids[0])
    p = _phone(fidelity="curated_report")
    m = p.message("03-04 09:00", "text", out=True)
    assert "speaks for more" in _says(p, claim, m, searches=[_whole_app(p, "messages")])


# ---------------------------------------------------------------- until, beginning, the end


@pytest.mark.parametrize(
    ("claim", "text", "right"),
    [
        ("ADEYEMI wrote that she had the van until Sunday.", "got the van til sunday", True),
        ("ADEYEMI wrote that she had the van until Monday.", "got the van til sunday", False),
        (
            "ADEYEMI wrote that it was Sam, who had the van until Sunday.",
            "sam. van til sunday",
            True,
        ),
        (
            "ADEYEMI wrote that it was Sam, who had the van until Monday.",
            "sam. van til sunday",
            False,
        ),
        (
            "ADEYEMI wrote that it was Sam, who had the van until Sunday.",
            "no van til sunday",
            False,
        ),
        ("ADEYEMI wrote it was Sam, and texted QUILL until Sunday.", "sam. van til sunday", False),
        ("ADEYEMI texted QUILL until Sunday.", "got the van til sunday", False),
    ],
)
def test_until_a_day_that_the_message_itself_names(claim: str, text: str, right: bool):
    p = _phone()
    got = _says(p, claim, p.message("03-04 10:00", text))
    assert (got == "") is right, got


@pytest.mark.parametrize(
    ("day", "right"), [("Sunday, March 8, 2026", True), ("Sunday, March 15, 2026", False)]
)
def test_the_date_of_such_a_day_is_the_next_one(day: str, right: bool):
    p = _phone()
    m = p.message("03-04 10:00", "got the van til sunday")
    got = _says(p, f"ADEYEMI wrote that she had the van until {day}.", m)
    assert (got == "") is right, got


def _exchange(near: bool = False) -> tuple[str, Phone, list[str]]:
    p = _phone()
    ids = [
        p.message(f"03-04 10:{m}", f"note {m}", out=n % 2 == 0)
        for n, m in enumerate(("02", "09", "20", "31"))
    ]
    if near:
        p.message("03-04 09:40", "an earlier one")
    return (
        "On March 4, 2026, beginning at {}, QUILL and ADEYEMI exchanged text messages until {}."
        " The exchange totaled four messages.",
        p,
        ids,
    )


def _exchange_refused(claim: str, p: Phone, ids: list[str]) -> str:
    texts = dict(zip(ids, ("note 02", "note 09", "note 20", "note 31"), strict=True))
    a, b = claim.index(" QUILL"), claim.index("until")
    c = claim.index(" The exchange")
    cite = [(i, t) for i, t in texts.items()]
    return p.refused(
        claim,
        part(claim[:a], "shown", cite[0]),
        part(claim[a:b], "shown", *cite),
        part(claim[b:c], "shown", cite[-1]),
        part(claim[c:], "shown", *cite),
    )


def test_an_exchange_begins_and_ends_with_the_messages_the_claim_counts():
    claim, p, ids = _exchange()
    assert _exchange_refused(claim.format("10:02 a.m.", "10:31 a.m."), p, ids) == ""
    assert _exchange_refused(claim.format("10:02 a.m.", "11:31 a.m."), p, ids) != ""
    claim, p, ids = _exchange(near=True)  # one more, minutes before it "began"
    got = _exchange_refused(claim.format("10:02 a.m.", "10:31 a.m."), p, ids)
    assert "'beginning' speaks for more" in got


def test_to_the_end_of_that_month_is_a_period():
    p = _phone()
    before, inside = p.message("03-20 10:00", "u up?"), p.message("03-28 10:00", "u ok?")
    claim = "From March 26, 2026 to the end of that month, QUILL and ADEYEMI were not in contact."
    assert _says(p, claim, inside, finding="differs") == ""
    assert "breaks no 'not'" in _says(p, claim, before, finding="differs")


def test_the_call_that_began_at_an_hour():
    p = _phone()
    a = p.call("03-04 20:43:03", 97, app="FaceTime")
    b = p.call("03-04 20:43:07", 93, app="FaceTime")
    claim = "QUILL spoke in the FaceTime call that began at about {} p.m. on March 4, 2026."
    words = claim[claim.index("in the") :]
    for hour, right in (("8:43", True), ("9:43", False)):
        text = claim.format(hour)
        got = p.refused(
            text,
            part("QUILL spoke ", "open", a),
            part(words.format(hour), "shown", a, b),
        )
        assert (got == "") is right, got


def test_a_sentence_ends_with_the_stop_inside_a_quote():
    p = _phone()
    same = "your lamp is ready"
    a, b = p.message("03-04 09:35", same), p.message("03-09 12:20", same)
    lead = 'QUILL twice received a text message that read "your lamp is ready."'
    told = " The first arrived on March {}, 2026, at 9:35 a.m."
    for day, right in ((4, True), (9, False)):
        got = p.refused(
            lead + told.format(day),
            part(lead, "shown", (a, same), (b, same), searches=[used(p, "messages")]),
            part(told.format(day), "shown", (a if right else b, same)),
        )
        assert (got == "") is right, got


# ---------------------------------------------------------------- days of a denial


def test_the_days_of_a_denial_differ_with_it_and_not_alone():
    p = _phone()
    c = p.call("03-04 10:00")
    claim = "QUILL made no call to ADEYEMI on March 4, 2026."
    at = claim.index(" on March")
    both = (part(claim[:at], "differs", c), part(claim[at:], "differs", c))
    assert p.refused(claim, *both) == ""
    plain = claim.replace("made no call", "made a call")
    at = plain.index(" on March")
    got = p.refused(plain, part(plain[:at], "shown", c), part(plain[at:], "differs", c))
    assert "so it does not differ" in got


# ---------------------------------------------------------------- one clause, two records


@pytest.mark.parametrize(
    ("kind", "note", "at", "right"),
    [
        ("video", "Video chat started", "10:00:00", True),
        ("voice", "Video chat started", "10:00:00", False),
        ("video", "Video chat started", "10:01:00", False),
        ("video", "want a video chat", "10:00:00", False),
    ],
)
def test_an_apps_own_note_at_the_second_of_a_call(kind: str, note: str, at: str, right: bool):
    p = _phone()
    p.account(NOOR, "Instagram", tie="noor")
    c = p.call("03-04 10:00:00", 81, way="incoming", app="Instagram")
    m = p.message(f"03-04 {at}", note, app="Instagram")
    claim = f"QUILL received an Instagram {kind} call of 81 seconds from ADEYEMI."
    a, b = claim.index(kind), claim.index(" of 81")
    got = p.refused(
        claim,
        part(claim[:a], "shown", c),
        part(claim[a:b], "shown", (m, note)),
        part(claim[b:], "shown", c),
    )
    assert (got == "") is right, got


def test_what_came_back_minutes_later_is_an_event_of_its_own():
    p = _phone()
    a = p.message("03-04 15:23", "send me the list?")
    b = p.message("03-04 15:26", "lamps, rope, tape", out=True)
    words = (
        "ADEYEMI asked for a list,",
        " and in about three minutes",
        " a text went back to ADEYEMI from QUILL.",
    )
    first, last = (a, "send me the list?"), (b, "lamps, rope, tape")
    for gap, right in (("three", True), ("one", False)):
        mid = words[1].replace("three", gap)
        got = p.refused(
            words[0] + mid + words[2],
            part(words[0], "shown", first),
            part(mid, "shown", first, last),
            part(words[2], "shown", last),
        )
        assert (got == "") is right, got


def test_a_length_cut_from_its_call_is_still_a_length():
    p = _phone()
    p.call("03-04 09:58:09", 17)
    c = p.call("03-04 10:00", 81)
    claim = "QUILL placed a call of {} to ADEYEMI. Two minutes before it she had placed another."
    for length, right in (("81 seconds", True), ("111 seconds", False)):
        text = claim.format(length)
        a, b = text.index("of "), text.index(" Two")
        got = p.refused(
            text,
            part(text[:a], "shown", c),
            part(text[a:b], "shown", c),
            part(text[b:], "open", c),
        )
        assert (got == "") is right, got


# ---------------------------------------------------------------- who


@pytest.mark.parametrize(
    ("name", "right"), [("Sam from Brightwell", True), ("Bob from Brightwell", False),
                        ("Sam from Dunmore", False)]
)  # fmt: skip
def test_a_name_somebody_gave_is_in_the_message(name: str, right: bool):
    p = _phone()
    m = p.message("03-04 10:00", "Hello, this is Sam from Brightwell! your lamp is ready")
    claim = f'QUILL got a text in which a sender giving the name {name} wrote "your lamp is ready".'
    got = _says(p, claim, m)
    assert (got == "") is right, got


@pytest.mark.parametrize(
    ("claim", "right"),
    [
        ("The text message was aimed at adults.", True),
        ("The text message was aimed at teachers.", False),
        ("The text message was sent to adults.", False),
    ],
)
def test_whom_a_message_is_aimed_at_is_no_side(claim: str, right: bool):
    p = _phone()
    got = _says(p, claim, p.message("03-04 10:00", "New class for adults! Join today"))
    assert (got == "") is right, got


def test_a_reason_that_tells_of_another_record():
    p = _phone()
    m = p.message("03-04 10:00", "bring the lamps", out=True)
    p.message("03-04 11:30", "no rope")
    claim = "QUILL texted ADEYEMI."
    assert _says(p, claim, m, why="At 11:30 a.m. ADEYEMI texted QUILL of the rope.") == ""
    got = _says(p, claim, m, why="At 10:00 a.m. ADEYEMI texted QUILL.")
    assert "the reason says who" in got and "leave out that sentence" in got


# ---------------------------------------------------------------- words of a record


def test_a_request_shows_that_the_message_asks():
    p = _phone()
    m = p.message("03-04 10:00", "can u hold the 6 lamps til friday")
    for claim, right in (
        ('ADEYEMI sent a request to hold "the 6 lamps".', True),
        ('ADEYEMI wrote of holding "the 6 lamps".', False),
    ):
        got = _says(p, claim, m)
        assert (got == "") is right, got


@pytest.mark.parametrize(
    ("words", "right"),
    [("a picture link", True), ("a picture", False), ("a video link", False)],
)
def test_a_link_to_a_picture_is_a_link(words: str, right: bool):
    p = _phone()
    m = p.message("03-04 10:00", "https://pics.example.com/a/lamp.jpg")
    got = _says(p, f"ADEYEMI sent {words}.", m)
    assert (got == "") is right, got


@pytest.mark.parametrize(
    ("meaning", "cite_all", "right"),
    [("copper pipe", True, True), ("stolen rope", True, False), ("copper pipe", False, False)],
)
def test_what_a_quoted_term_meant(meaning: str, cite_all: bool, right: bool):
    p = _phone()
    a = p.message("03-04 10:00", "the sticks are in the shed", out=True)
    b = p.message("03-04 10:01", "the copper ones?")
    c = p.message("03-04 10:02", "ya the copper", out=True)
    lead = 'QUILL texted ADEYEMI "the sticks are in the shed";'
    tail = f' "the sticks" meant {meaning}.'
    cited = [(b, "the copper ones?"), (c, "ya the copper")][: 2 if cite_all else 1]
    got = p.refused(
        lead + tail,
        part(lead, "shown", (a, "the sticks are in the shed")),
        part(tail, "shown", *cited),
    )
    assert (got == "") is right, got


def test_a_reason_may_quote_the_name_a_phone_saved_for_the_number_beside_it():
    p = _phone()
    m = p.message("03-04 10:00", "bring the lamps")
    p.conn.execute(
        "INSERT INTO contacts VALUES ('contact:p1:9', 'p1', 'k9', 'dev:p1', 'Otis L', ?)", (OTTO,)
    )
    claim = "QUILL received a text message."
    check = AnswerCheck(p.conn)

    def got(why: str) -> list[str]:
        one = part(claim, "shown", (m, "bring the lamps"), why=why)
        return problems(check, claim, ClaimAnswer.model_validate({"parts": [one]}), [])

    assert got(f'The phone saves {OTTO} as "Otis L", another number.') == []
    assert "quotes words no record" in got(f'The phone saves {OTTO} as "Otis Lane".')[0]
    assert "quotes words no record" in got(f'The phone saves {NOOR} as "Otis L".')[0]


# ---------------------------------------------------------------- which record is meant


def test_the_length_of_a_call_beside_a_quoted_message_is_the_calls():
    words = "bring the green lamps over"
    lead = f'QUILL texted ADEYEMI "{words}" on March 4, 2026.'

    def got(length: str, late: bool = False) -> str:
        p = _phone()
        m = p.message("03-04 10:00", words, out=True)
        cited = p.call("03-04 10:03", 240)
        if late:  # another call, hours later, is not the one that came next
            cited = p.call("03-04 18:00", 60)
        tail = f" A call to ADEYEMI minutes later lasted {length}."
        return p.refused(lead + tail, part(lead, "shown", (m, words)), part(tail, "differs", cited))

    assert got("one minute") == ""
    assert got("nine minutes", late=True) != ""


@pytest.mark.parametrize(("when", "right"), [("03-04 12:00", True), ("03-04 08:00", False)])
def test_a_last_message_is_broken_only_by_a_later_one(when: str, right: bool):
    p = _phone()
    m = p.message("03-04 10:00", "bring the green lamps over", out=True)
    other = p.message(when, "and the rope", out=True)
    lead = 'On March 4, 2026, QUILL texted ADEYEMI "bring the green lamps over".'
    tail = " It was the last text message between them that day."
    got = p.refused(
        lead + tail,
        part(lead, "shown", (m, "bring the green lamps over")),
        part(tail, "differs", (other, "and the rope")),
    )
    assert (got == "") is right, got


@pytest.mark.parametrize(("item", "right"), [("contact", True), ("text message", False)])
def test_a_later_call_breaks_a_last_contact_and_no_last_message(item: str, right: bool):
    p = _phone()
    words = "bring the green lamps over"
    m, c = p.message("03-04 10:00", words, out=True), p.call("03-04 12:00")
    lead = f'On March 4, 2026, QUILL texted ADEYEMI "{words}".'
    tail = f" It was the last {item} between them that day."
    got = p.refused(lead + tail, part(lead, "shown", (m, words)), part(tail, "differs", c))
    assert (got == "") is right, got


def test_a_meaning_the_cited_messages_do_not_name():
    p = _phone()
    a = p.message("03-04 10:00", "sticks, the copper ones?")
    b = p.message("03-04 10:02", "ya sticks are the copper", out=True)
    both = ((a, "sticks, the copper ones?"), (b, "ya sticks are the copper"))
    for meaning, right in (("copper pipe", True), ("stolen rope", False)):
        claim = f'In that chat "sticks" meant {meaning}.'
        assert (p.refused(claim, part(claim, "shown", *both)) == "") is right


@pytest.mark.parametrize(("when", "right"), [("10:05", True), ("10:20", False)])
def test_between_those_two_messages_stands_a_third_record(when: str, right: bool):
    p = _phone()
    a = p.message("03-04 10:00", "bring the lamps", out=True)
    b = p.message("03-04 10:10", "on my way")
    c = p.call(f"03-04 {when}")
    lead = (
        'On March 4, 2026, QUILL texted ADEYEMI "bring the lamps", and ADEYEMI texted QUILL'
        ' "on my way".'
    )
    tail = " Between those two messages QUILL called ADEYEMI."
    both = [(a, "bring the lamps"), (b, "on my way")]
    cut = lead.index(" and ADEYEMI")
    got = p.refused(
        lead + tail,
        part(lead[:cut], "shown", both[0]),
        part(lead[cut:], "shown", both[1]),
        part(tail, "shown", *both, c),
    )
    assert (got == "") is right, got


def test_a_wrong_length_after_a_sentence_that_ends_in_an_hour():
    p = _phone()
    c = p.call("03-04 14:26", 60)
    claim = "QUILL called ADEYEMI at about 2:26 p.m. The call lasted {} on March 4, 2026."
    assert _says(p, claim.format("one minute"), c) == ""
    assert "lasted" in _says(p, claim.format("nine minutes"), c)


# ---------------------------------------------------------------- order, answers, documents


def test_before_the_call_places_the_act_that_comes_next():
    p = _phone()
    words = "bring the green lamps over"
    m, c = p.message("03-04 09:59", words, out=True), p.call("03-04 10:00")
    claim = "QUILL called ADEYEMI on March 4, 2026. A minute {} the call, she had texted ADEYEMI."
    for way, right in (("before", True), ("after", False)):
        text = claim.format(way)
        at = text.index(" A minute")
        got = p.refused(text, part(text[:at], "shown", c), part(text[at:], "shown", c, (m, words)))
        assert (got == "") is right, got


def test_an_answer_beside_what_it_answered():
    p = _phone()
    a = p.message("03-04 10:00", "are the lamps in?", out=True)
    b = p.message("03-04 10:02", "all in now")
    later = p.message("03-04 10:05", "good", out=True)
    texts = {a: "are the lamps in?", b: "all in now", later: "good"}
    claim = "The number ending in 0143 answered two minutes later."
    ends = NOOR[-4:]
    claim = claim.replace("0143", ends)
    assert p.refused(claim, part(claim, "shown", (b, texts[b]), (a, texts[a]))) == ""
    assert p.refused(claim, part(claim, "shown", (later, "good"), (a, texts[a]))) != ""


def _by_document(document: str, claim: str, far: str, why: str) -> str:
    p = _phone()
    p.account(far)
    m = p.message("03-04 10:00", "bring the lamps", out=True, far=far)
    check = AnswerCheck(p.conn)
    check.who.document = document
    one = part(claim, "shown", (m, "bring the lamps"), why=why)
    return " / ".join(check.problems(claim, ClaimAnswer.model_validate({"parts": [one]})))


def test_a_document_that_gives_a_label_its_number():
    far = "+17185550147"
    for used_, number, right in (
        ("used the phone number", "(718) 555-0147", True),
        ("used the phone number", "(718) 555-0199", False),
        ("telephoned", "(718) 555-0147", False),
    ):
        document = f"A source (CW-4) {used_} {number} during the inquiry."
        got = _by_document(
            document, "QUILL texted CW-4.", far, f"The document says CW-4 used {number}."
        )
        assert (got == "") is right, got


def test_a_line_break_in_what_a_search_printed():
    p = _phone()
    m = p.message("03-04 10:00", "bring the lamps")
    claim = "QUILL received a text message."
    printed = ['text: "first line\\nsecond row here"']
    for quote, right in (("second row here", True), ("third row here", False)):
        one = part(claim, "shown", (m, "bring the lamps"), why=f'Another text reads "{quote}".')
        answer = ClaimAnswer.model_validate({"parts": [one]})
        assert (problems(AnswerCheck(p.conn), claim, answer, printed) == []) is right


# ---------------------------------------------------------------- what the refusals say


def test_a_refusal_names_the_word_and_the_form_that_would_pass():
    p = _phone()
    m = p.message("03-04 10:00", "stay off the roof", out=True)
    claim = 'QUILL warned ADEYEMI to "stay off the roof".'
    said = (m, "stay off the roof")
    got = _says(p, claim, m)
    assert "Put 'warned' alone in a part of its own, open" in got
    assert (
        p.refused(
            claim,
            part("QUILL ", "shown", said),
            part("warned", "open", said),
            part(' ADEYEMI to "stay off the roof".', "shown", said),
        )
        == ""
    )
    got = _says(p, "QUILL texted the teachers.", m)
    assert "make 'the teachers' a part of its own, open" in got

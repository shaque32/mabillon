"""Where a claim's quotes stand and whether a record holds one (core/audit/claim_marks.py).

Bug hunt of 2026-12-30, R21: a quote in single or angle marks was not read as a quote at all, and
a quote that cut a number of the message short ("meet me at 5" of "meet me at 5:30") was called
shown. So was a number the claim gives in its own words when the message has it only as a piece of a
longer one. Everything here is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from core.audit.claim_marks import even, holds
from core.audit.claim_search import _turned_down
from tests.test_claim_search_checks import Phone, part

DAY = "On March 4, 2026, QUILL texted NOOR, "


def _answer(claim: str, body: str, finding: str) -> str:
    p = Phone()
    m = p.message("03-04 10:00", body, out=True)
    return p.refused(claim, part(claim, finding, (m, body)))


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("texted 'bring the lamp' at noon", "texted “bring the lamp” at noon"),
        ("texted ‘don’t go’ at noon", "texted “don’t go” at noon"),
        ("texted «oui», „ja“ and ‹no›", "texted “oui”, “ja” and “no”"),
        ("wrote 'yes','no'", "wrote “yes”,“no”"),
        # an apostrophe inside a quote ends none
        ("'don't go' and 'I'm out'.", "“don't go” and “I'm out”."),
        ("'bring the drivers' keys' on March 12", "“bring the drivers' keys” on March 12"),
        ("'bring the keys' to the drivers' lot", "“bring the keys” to the drivers' lot"),
        ("'we goin' to the lot' on March 4", "“we goin' to the lot” on March 4"),
        ("wrote 'meet 'em at 5' then", "wrote “meet 'em at 5” then"),
        ('"yes," and then "no"', "“yes,” and then “no”"),
        # one quote ends before the next opens, also where the next opens with a figure
        ("‘what time’. He wrote, ‘11. side lane’.", "“what time”. He wrote, “11. side lane”."),
        ("saved as 'Hollis' posted '22 pizzas'.", "saved as “Hollis” posted “22 pizzas”."),
        ("'team name.' Later, 'im full'.", "“team name.” Later, “im full”."),
        # a quote inside a quote is part of it
        ("'she said \"go\" twice'", "“she said 'go' twice”"),
        # and an apostrophe that quotes nothing
        ("the drivers' phones and the '98 Civic", None),
        ("QUILL's car, 5'11, rock 'n' roll", None),
        ("the drivers' lot 'til noon", None),
        ("\"it's 'fine' now\" and “the 'TARGET'”", "“it's 'fine' now” and “the 'TARGET'”"),
    ],
)
def test_a_quote_in_any_marks_is_read_as_one_in_double_marks(written, read):
    assert even(written) == (read or written)
    assert len(even(written)) == len(written)


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("meet me at 5:30", "meet me at 5"),
        ("5:30 works", "30 works"),
        ("bring 1,500", "bring 1"),
        ("need 2.5 today", "need 2"),
        ("it costs $1.5k", "it costs $1"),
        ("bring 2 1/2 kilos", "bring 2"),
        ("bring ½ kilo", "bring 1"),
        ("bring 3-5 now", "bring 3.5 now"),
        ("€500", "$500"),
        ("bring €500 now", "bring $500 now"),
        ("-5 out", "5 out"),
    ],
)
def test_a_quote_that_cuts_a_number_is_not_what_the_message_says(body, quote):
    assert not holds(body, quote)
    claim = f'{DAY}"{quote}".'
    assert "are not in the records it cites" in _answer(claim, body, "shown")
    assert _answer(claim, body, "differs") == ""


@pytest.mark.parametrize(
    ("body", "quote"),
    [
        ("meet me at 5", "meet me at 5."),
        ("meet at 5, back door", "meet at 5"),
        ("meet at 5, 6 or 7", "meet at 5"),
        ("at 5:30 or at 5", "at 5"),
        ("meet me at 5:30", "meet me at 5:30"),
        ("bring $500 now", "$500 now"),
        ("50% off", "50% off"),
        ("call 646-555-0133", "646-555-0133"),
        ("Room 12 is open", "room 12"),
    ],
)
def test_a_quote_of_a_whole_number_stands(body, quote):
    assert holds(body, quote)
    claim = f'{DAY}"{quote}".'
    assert _answer(claim, body, "shown") == ""
    if quote != "646-555-0133":  # "differs" for a telephone number quoted right is not refused
        assert _answer(claim, body, "differs") != ""


@pytest.mark.parametrize("marks", ["'{}'", "‘{}’", "«{}»", "„{}“", "`{}`"])
@pytest.mark.parametrize(
    ("quote", "body", "fits"),
    [
        ("bring the lamp tonight", "bring the lamp tonight", True),
        ("bring the money tonight", "bring the lamp tonight", False),
        ("yes", "ok", False),
        ("don't call me", "don’t call me", True),
        ("don't call me", "don't text me", False),
        ("bring the drivers' keys", "bring the drivers' keys", True),
        ("bring the drivers' keys", "bring the drivers' bags", False),
        ('she said "go" twice', 'she said "go" twice', True),
        ('she said "go" twice', 'she said "no" twice', False),
        ("get 'em at 5", "get 'em at 5:30", False),
        ("meet ... at 5", "meet me at 5", True),
        ("meet ... at 5", "meet me at 5:30", False),
    ],
)
def test_a_misquote_is_refused_in_any_marks(marks, quote, body, fits):
    claim = f"{DAY}{marks.format(quote)}."
    assert (_answer(claim, body, "shown") == "") is fits
    assert (_answer(claim, body, "differs") == "") is not fits


@pytest.mark.parametrize("marks", ['"{}"', "'{}'", "«{}»"])
def test_marks_around_a_name_or_one_word_read_as_double_ones_do(marks):
    lamp, noor = marks.format("lamp"), marks.format("NOOR")
    claim = f"On March 4, 2026, QUILL texted {noor} the word {lamp}."
    assert _answer(claim, "bring the lamp", "shown") == ""
    assert "'lamp' are not in" in _answer(claim, "bring the coat", "shown")


def test_a_quote_that_runs_over_two_parts_is_read_whole():
    p = Phone()
    m = p.message("03-04 10:00", "bring the lamp tonight", out=True)
    for word, fits in (("lamp", True), ("money", False)):
        words = [f"{DAY}'bring the", f"{word} tonight'."]
        parts = [part(w, "shown", (m, "bring the lamp tonight")) for w in words]
        check = AnswerCheck(p.conn)
        why = check.problems(" ".join(words), ClaimAnswer.model_validate({"parts": parts}))
        assert (why == []) is fits


@pytest.mark.parametrize("marks", ['"{}"', "“{}”", "'{}'", "«{}»"])
def test_the_words_between_two_quotes_are_no_quote(marks):
    """The claim of the 880 that passed in single marks and not in straight ones: read from the
    second mark of the first quote on, `," and later QUILL wrote, "` was taken for a quote."""
    p = Phone()
    lot = p.message("03-04 10:00", "4 spools of wire, 250 ft each", out=True)
    yes = p.message("03-04 10:20", "1.8 for the lot, cash", out=False)
    works = p.message("03-04 10:27", "1800 works. sat", out=True)
    said = [
        ("On March 4, 2026, at 10:00 UTC, QUILL offered NOOR", "open", (lot, "4 spools of wire")),
        (f"a lot of {marks.format('4 spools of wire, 250 ft each.')}", "shown",
         (lot, "4 spools of wire, 250 ft each")),
        (f"NOOR answered {marks.format('1.8 for the lot, cash,')}", "shown",
         (yes, "1.8 for the lot, cash")),
        ("and about seven minutes after that", "shown", (yes, "1.8 for the lot, cash"),
         (works, "1800 works. sat")),
        (f"QUILL wrote, {marks.format('1800 works. sat.')}", "shown", (works, "1800 works. sat")),
    ]  # fmt: skip
    parts = [part(w, finding, *cited) for w, finding, *cited in said]
    claim = " ".join(w for w, *_ in said)
    assert AnswerCheck(p.conn).problems(claim, ClaimAnswer.model_validate({"parts": parts})) == []


def test_a_reason_names_a_part_by_the_answers_own_words():
    """A second answer is held to what the first one's refused parts were called, and the log
    finds those by the part's words: in the marks the answer has them, not as the checks do."""
    p = Phone()
    p.message("03-04 10:00", "bring the lamp", out=True)
    other = p.message("03-04 10:05", "bring the coat", out=True)
    claim = f"{DAY}'bring the lamp'."
    answer = ClaimAnswer.model_validate({"parts": [part(claim, "shown", (other, "bring"))]})
    why = AnswerCheck(p.conn).problems(claim, answer)
    assert why and all(x.startswith(f"part {claim[:60]!r}: ") for x in why)
    (down,) = _turned_down(claim, answer, why)
    assert down.finding == "shown"


@pytest.mark.parametrize(
    ("said", "body"),
    [
        ("to meet at 5", "meet me at 5:30"),
        ("to meet at five", "meet me at 5:30"),
        ("to meet at 5", "meet me at 5.30"),
        ("to meet around 5", "meet me at 5:30"),
        ("to be there by 5", "be there by 5:45"),
        ("to sell at 5", "sell at 5,000"),
        ("to bring 30 lamps", "5:30 bring lamps"),
        ("to bring 2 lamps", "bring 2.5 lamps"),
        ("to bring 2 lamps", "bring 2 1/2 lamps"),
        ("to bring 1 lamp", "bring 1,500 lamps"),
        ("to wait 2 hours", "wait 2.5 hours"),
        ("to bring $1", "bring $1,500"),
        ("to bring $1", "bring $1.5k"),
        ("to bring $136", "bring $136.16"),
        ("to meet at 5", "come at 5:30 not 5"),
        ("to meet at 5", "meet me at 5-6"),
    ],
)
def test_a_number_that_is_only_a_piece_of_the_messages_is_not_shown(said, body):
    why = _answer(f"On March 4, 2026, QUILL told NOOR {said}.", body, "shown")
    assert "stands in no message" in why or "the message it cites says" in why


@pytest.mark.parametrize(
    ("said", "body"),
    [
        ("to meet at 5", "meet me at 5"),
        ("to meet at 5", "meet me at 5:00"),
        ("to meet at about 5", "meet me at 5:03"),
        ("to meet after 5", "meet me at 5:30"),
        ("to meet at 5:30", "meet me at 5:30"),
        ("to meet at 5-6", "meet me at 5-6"),
        ("to bring 2 lamps", "bring 2 lamps"),
        ("to bring about 2 lamps", "bring 2.5 lamps"),
        ("to bring 30 lamps", "5:30 bring 30 lamps"),
        ("to bring $136.16", "bring $136.16"),
        ("to bring about $136", "bring $136.16"),
        ("to bring $5", "bring $5.00"),
        ("to bring $5,000", "bring $5000"),
        ("to bring $1,500", "bring 1.5k"),
        ("to wait about 2 hours", "wait 2.5 hours"),
    ],
)
def test_a_number_that_stands_in_the_message_itself_is(said, body):
    assert _answer(f"On March 4, 2026, QUILL told NOOR {said}.", body, "shown") == ""


@pytest.mark.parametrize(
    ("said", "body"),
    [
        ("to meet at 5", "meet me at 5"),
        ("to meet at 5", "ok, meet me at 5 p.m."),
        ("to meet at 5", "meet me at 5:00 tomorrow"),
        ("to meet at five", "meet me at 5"),
        ("to meet at 5 p.m.", "meet me at 5pm"),
        ("to bring 2 lamps", "bring me 2 lamps"),
        ("to bring $5", "bring me $5"),
        ("to bring 1,500", "bring me 1.5k"),
    ],
)
def test_the_number_the_message_gives_is_no_difference(said, body):
    why = _answer(f"On March 4, 2026, QUILL told NOOR {said}.", body, "differs")
    assert "it does not differ" in why


@pytest.mark.parametrize(
    ("said", "body"),
    [
        ("to meet at 5", "meet me at 5:30"),
        ("to meet at 5", "meet me at 6"),
        ("to meet at 5", "meet me at 5 or 6"),
        ("to meet at 5", "meet me after 5"),
        ("to meet at 5", "dont meet me at 5"),
        ("to meet at 5", "5 is too early, meet me later"),
        ("to meet at 5", "meet me at the lot, 5 people are here"),
        ("to meet at 5", "let me meet at 5"),
        ("to meet at 5 p.m.", "meet me at 5 am"),
        ("to meet SOLL at 5", "meet me at 5"),
        ("to pay 40", "ill pay you 40"),
        ("to pay 40", "they pay me 40"),
        ("to pay $40", "pay me £40"),
        ("to bring $5", "bring me 5 lamps"),
        ("to wait 5 minutes", "wait 5 hours"),
    ],
)
def test_and_what_differs_beside_the_number_still_does(said, body):
    assert _answer(f"On March 4, 2026, QUILL told NOOR {said}.", body, "differs") == ""


CHANGED = [
    *(("to meet at 5", f"meet me {w} 5") for w in (
        "before", "by", "after", "until", "till", "from", "since", "past", "around", "about",
        "no later than", "not at", "over", "almost at", "between 4 and")),
    ("to meet at 5", "meet at 5 or 6"),
    ("to meet at 5", "meet at 5-6"),
    ("to meet at 5", "meet at 5 to 7"),
    ("to meet at 5", "meet at 5ish"),
    ("to meet at 5", "come at 5:30 not 5"),
    ("to meet at 5 p.m.", "meet after 5"),
    ("to meet at 5:30", "meet by 5:30"),
    ("to use door 6", "use door 6 or 9"),
    ("to bring 5 lamps", "bring at least 5 lamps"),
    ("to bring 5 lamps", "bring up to 5 lamps"),
    ("to bring 5 lamps", "bring 5+ lamps"),
    ("to wait 5 minutes", "wait at least 5 min"),
    ("to wait 5 hours", "wait 5 minutes"),
    ("to bring $5", "bring 5 lamps"),
    ("to bring $5", "bring £5"),
    ("to bring $1,800", "bring under $1800"),
    ("to bring $5", "bring 5 brass lamps"),
    ("to bring 5 lbs", "bring 5 kg"),
]  # fmt: skip


@pytest.mark.parametrize(("said", "body"), CHANGED)
def test_a_number_with_a_word_on_it_is_not_the_bare_one(said, body):
    claim = f"On March 4, 2026, QUILL told NOOR {said}."
    assert "the message it cites says" in _answer(claim, body, "shown")


@pytest.mark.parametrize(
    ("said", "body"),
    [
        ("to meet after 5", "meet me after 5"),
        ("to meet about 5", "meet me around 5"),
        ("to meet by 5", "be there no later than 5"),
        ("to meet at 5 or 6", "meet at 5-6"),
        ("to meet between 5 and 6", "meet 5-6"),
        ("to use door 6 or door 9", "use door 6 or 9"),
        ("to meet at 5", "meet at 5, no later than 5"),
        ("to bring $5", "bring 5 bucks"),
        ("to bring 5 lbs", "bring 5 pounds"),
        ("to bring 5 lamps", "bring 5 lamps by 6"),
        ("to bring 200 lamps", "bring 200 lamps, not 300"),
        ("to bring 5 lamps", "bring 5 lamps https://example.org/?q=5+to+6"),
    ],
)
def test_a_word_of_the_same_sense_or_on_another_number_changes_nothing(said, body):
    assert _answer(f"On March 4, 2026, QUILL told NOOR {said}.", body, "shown") == ""

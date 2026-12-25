"""An order word never puts a far record at the stated time (page review, 2026-12-25).

"On March 1, 2026, PETROV then told REYES "got the money, come get it"" printed "Matches. The
records the sentence names are in the order it states." for the message of March 18. Made
sentences on synthetic case01's paragraph 12 (the message is at 5:40:09 p.m. EDT on March 18):
an order matches only when the record is also at the stated time; otherwise the row says the
order and the distance ("Order or distance stated"), or, for a date with an order word that takes no
object, it reads as at that date and differs. A date with "after" or "before" and its object
beside it reads both ways (overseer, 2026-12-25): never an order, never flagged. All data is
synthetic.
"""

from __future__ import annotations

import html
import re
import shutil
import sqlite3
from pathlib import Path

import pytest

from core.audit.invariants import check_report_text
from core.db import connect
from core.report.timeline import compute, timeline_rows, timeline_summary
from core.timeline.check import STATUS_TEXT, TimelineRow
from core.timeline.settings import Settings
from eval import run_pipeline

PARA = "para:d5661ccd5bf38cb1:3:13"
QUOTE = '"got the money, come get it"'


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("order") / "case01.db"
    run_pipeline.build_case("case01", path).close()
    return path


@pytest.fixture
def conn(built, tmp_path) -> sqlite3.Connection:
    copy = tmp_path / "case.db"
    shutil.copy(built, copy)
    c = connect(copy)
    yield c
    c.close()


def _row(conn: sqlite3.Connection, sentence: str) -> TimelineRow:
    with conn:
        conn.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = ?", (sentence, PARA))
    views = compute(conn, Settings(), gaps=False)
    (r,) = [r for r in views.rows if r.stated.paragraph_id == PARA]
    out = timeline_rows([r], views.data)
    check_report_text(out)
    # the report prints the row's summary, word for word
    assert " ".join(r.summary.split()) in " ".join(
        html.unescape(re.sub(r"<[^>]+>", "", out)).split()
    )
    return r


def _day(day: str, word: str) -> str:
    return f"12. On {day}, 2026, PETROV {word}told REYES {QUOTE}."


def _moment(at: str, word: str) -> str:
    return f"12. At {at} on March 18, 2026, PETROV called REYES; {word}PETROV told REYES {QUOTE}."


BARE = ["then ", "later ", "afterwards ", "subsequently ", "earlier "]
OBJECT = ["after that call ", "before that ", "shortly after "]
DISTANCE = ["two weeks later ", "ten minutes later "]


@pytest.mark.parametrize("word", ["", *BARE, *OBJECT, *DISTANCE])
@pytest.mark.parametrize("day", ["March 1", "March 18", "March 20"])
def test_no_order_word_matches_a_record_off_the_stated_date(conn, day, word) -> None:
    r = _row(conn, _day(day, word))
    if r.status == "matches":
        assert day == "March 18" and word not in DISTANCE
        assert all(lk.ok for lk in r.links if lk.total)
    if day != "March 18":
        assert r.status in ("differs", "order", "apart"), (word, r.summary)


@pytest.mark.parametrize("word", ["", *BARE])
def test_a_date_with_an_order_word_and_no_object_is_read_as_that_date(conn, word) -> None:
    r = _row(conn, _day("March 1", word))
    assert r.status == "differs" and {lk.relation for lk in r.links} == {"at"}
    assert "16 days 16 h after it" in r.summary


def _unclear(word: str, distance: str) -> str:
    return (
        f'The sentence uses the word "{word}" with the date, so Mabillon cannot tell whether the '
        f"date is the message's own. The record is {distance} (2026-03-18 17:40:09 EDT)."
    )


@pytest.mark.parametrize(
    ("sentence", "word", "distance"),
    [
        (_day("March 1", "after that call "), "after", "16 days 16 h after it"),
        (
            f"12. On March 1, 2026, and after leaving the shop, PETROV told REYES {QUOTE}.",
            "after",
            "16 days 16 h after it",
        ),
        (
            f"12. On March 1, 2026, before he drove home, PETROV told REYES {QUOTE}.",
            "before",
            "16 days 16 h after it",
        ),
        (
            f"12. On March 1, 2026, PETROV was arrested, and after his release told REYES {QUOTE}.",
            "after",
            "16 days 16 h after it",
        ),
        (f"12. After his arrest on March 1, 2026, PETROV told REYES {QUOTE}.", "After",
         "16 days 16 h after it"),
        (f"12. Before his arrest on March 20, 2026, PETROV told REYES {QUOTE}.", "Before",
         "1 day 6 h before it"),
        (f"12. PETROV told REYES {QUOTE} before the arrest on March 1, 2026.", "before",
         "16 days 16 h after it"),
    ],
)  # fmt: skip
def test_a_date_with_an_order_word_and_its_object_reads_both_ways(
    conn, sentence, word, distance
) -> None:
    """The date may be the message's own or another event's: no order, no flag, and no word
    about the document's order (overseer, 2026-12-25)."""
    r = _row(conn, sentence)
    assert r.status == "apart" and STATUS_TEXT[r.status] == "Order or distance stated"
    assert [lk.relation for lk in r.links] == ["unclear"]
    assert not any(c.order_conflict for lk in r.links for c in lk.shown)
    assert r.summary == _unclear(word, distance)


@pytest.mark.parametrize(
    "sentence",
    [
        f"12. On March 18, 2026, before he drove home, PETROV told REYES {QUOTE}.",
        f"12. On March 18, 2026, and after leaving the shop, PETROV told REYES {QUOTE}.",
        f"12. After his arrest on March 18, 2026, PETROV told REYES {QUOTE}.",
    ],
)
def test_on_its_date_such_a_record_matches_with_no_word_on_order(conn, sentence) -> None:
    r = _row(conn, sentence)
    assert r.status == "matches"
    assert r.summary == "Records the sentence names are at the stated time (within 5 min)."


def test_a_distance_before_an_open_end_is_not_read(conn) -> None:
    r = _row(conn, f"12. Two days after March 16, 2026, PETROV told REYES {QUOTE}.")
    assert r.status == "unread" and STATUS_TEXT[r.status] == "Distance not read"
    assert r.summary == (
        "The sentence gives a distance from the stated time that Mabillon does not read; the "
        "record is within the stated time (2026-03-18 17:40:09 EDT)."
    )


def test_the_words_of_a_quote_are_not_read_as_an_order(conn) -> None:
    """A record named before its date: only the words between the two are read, not the quote's
    own words or the date's."""
    r = _row(conn, f"12. PETROV told REYES {QUOTE} after March 1, 2026.")
    assert r.status == "matches" and [lk.relation for lk in r.links] == ["at"]


@pytest.mark.parametrize("word", ["then ", "later ", "afterwards ", "after that call "])
def test_a_clock_time_with_an_order_word(conn, word) -> None:
    inside = _row(conn, _moment("5:40 p.m.", word))
    assert inside.status == "matches"
    # no word on order: within 5 min, the record may stand on either side of the time
    assert inside.summary == "Records the sentence names are at the stated time (within 5 min)."
    apart = _row(conn, _moment("5:25 p.m.", word))
    assert apart.status == "apart" and "is 14 min after it" in apart.summary
    assert _row(conn, _moment("2:40 p.m.", word)).status == "apart"
    # the record is before a time the document puts it after: the order differs, as before
    assert _row(conn, _moment("6:00 p.m.", word)).status == "order"


@pytest.mark.parametrize("at", ["5:40 p.m.", "5:25 p.m."])
def test_a_distance_the_sentence_gives_is_never_read_as_a_match(conn, at) -> None:
    r = _row(conn, _moment(at, "ten minutes later "))
    assert (
        r.status == ("unread" if at == "5:40 p.m." else "apart")
        and "by a distance Mabillon does not read" in r.summary
    )


def test_order_words_both_ways_read_no_order(conn) -> None:
    r = _row(conn, _moment("5:25 p.m.", "then, before REYES answered, "))
    assert r.status == "apart" and "so Mabillon reads no order" in r.summary


def test_the_summary_counts_rows_not_at_the_time(conn) -> None:
    _row(conn, _day("March 1", "after that call "))
    rows = compute(conn, Settings(), gaps=False).rows
    text = timeline_summary(rows, Settings())
    assert "1 names a record that is not at the stated time" in text


# The fidelity tracer's reading of 028538f6 (2026-12-25): each of these printed something the
# document does not say.


@pytest.mark.parametrize(
    "sentence",
    [
        # "prior" alone is no order word (v5 ¶23)
        f"12. At 5:40 p.m. on March 18, 2026, REYES's prior tenant sent {QUOTE}.",
        # on either side of the time by under 5 min, or no order read: no word on order
        f"12. At 5:43 p.m. on March 18, 2026, PETROV called REYES; after that call PETROV told "
        f"REYES {QUOTE}.",
        f"12. At 5:41 p.m. on March 18, 2026, then, before REYES answered, PETROV told REYES "
        f"{QUOTE}.",
    ],
)
def test_a_record_at_the_time_matches_with_no_word_on_order(conn, sentence) -> None:
    r = _row(conn, sentence)
    assert r.status == "matches"
    assert r.summary == "Records the sentence names are at the stated time (within 5 min)."


def test_a_distance_and_both_orders_at_the_time_is_not_said_to_be_off(conn) -> None:
    r = _row(
        conn, f"12. On March 18, 2026, two days later, before he left, PETROV told REYES {QUOTE}."
    )
    assert r.status == "unread" and "not at the stated time" not in r.summary
    assert "the record is within the stated time" in r.summary
    assert "also gives a distance Mabillon does not read" in r.summary


def test_following_a_date_is_after_it_by_a_distance_not_read(conn) -> None:
    r = _row(conn, f"12. Following March 18, 2026, PETROV told REYES {QUOTE}.")
    assert r.status == "unread" and "after the stated time by a distance" in r.summary


def test_an_order_word_inside_another_quote_is_not_read(conn) -> None:
    r = _row(
        conn, f'12. PETROV wrote "see you after work" on March 1, 2026 and told REYES {QUOTE}.'
    )
    assert r.status == "differs" and {lk.relation for lk in r.links} == {"at"}


@pytest.mark.parametrize("at", ["2:40 p.m.", "6:00 p.m."])
def test_a_clock_time_with_an_event_of_its_own_reads_both_ways(conn, at) -> None:
    """ "before he drove home" orders against the drive, not the time: no flag."""
    r = _row(
        conn, f"12. At {at} on March 18, 2026, before he drove home, PETROV told REYES {QUOTE}."
    )
    assert r.status == "apart" and [lk.relation for lk in r.links] == ["unclear"]
    assert r.summary.startswith('The sentence uses the word "before" with the time')


def test_a_sentence_about_absent_records_is_not_compared(conn) -> None:
    """A13 ¶72, v5 ¶107: a present record neither matches nor contradicts an absence."""
    r = _row(conn, f"12. The phone holds no message {QUOTE} before March 18, 2026.")
    assert r.status == "absent" and STATUS_TEXT[r.status] == "Absence not checked"
    assert "speaks of records that are absent" in r.summary
    assert r.links and r.links[0].total == 2  # the records it names stay listed


@pytest.mark.parametrize(
    "sentence",
    [
        f"12. On March 18, 2026, PETROV got no answer to his calls and told REYES {QUOTE}.",
        f"12. On March 18, 2026, PETROV, with no reply to his text messages, told REYES {QUOTE}.",
        f"12. On March 18, 2026, PETROV, who never returned calls, told REYES {QUOTE}.",
    ],
)
def test_a_sentence_that_names_a_present_record_is_no_absence(conn, sentence) -> None:
    """Its negation is not read: the row says where the record is, and no more."""
    r = _row(conn, sentence)
    assert r.status == "denial" and "The record is within the stated time" in r.summary


@pytest.mark.parametrize(
    "sentence",
    [
        f"12. The phone does not hold a message {QUOTE} on March 18, 2026.",
        f"12. PETROV did not tell REYES {QUOTE} on March 18, 2026.",
    ],
)
def test_a_sentence_that_denies_the_record_is_an_absence(conn, sentence) -> None:
    assert _row(conn, sentence).status == "absent"


def test_a_wrong_weekday_stays_flagged_beside_an_absence(conn) -> None:
    r = _row(conn, f"12. On Tuesday, March 18, 2026, the phone shows no message {QUOTE}.")
    assert r.status == "weekday"
    assert any("speaks of records that are absent" in n for n in r.notes)


def test_a_relative_clause_that_runs_to_the_record_is_its_own(conn) -> None:
    """ "the man who two weeks later sent 'x'": the clause's order words may be the record's."""
    r = _row(conn, f"12. On March 1, 2026, PETROV met the man who two weeks later sent {QUOTE}.")
    assert r.status == "times" and [lk.relation for lk in r.links] == ["unclear"]
    assert r.summary.startswith('The sentence also says "two weeks", and Mabillon does not read')


# Absence only where the negation governs the named record, before it in its own clause
# (overseer, 2026-12-25).


@pytest.mark.parametrize(
    "sentence",
    [
        f"12. PETROV sent no message saying {QUOTE} on March 18, 2026.",
        f"12. On March 18, 2026, PETROV did not send {QUOTE}.",
        f"12. No message reading {QUOTE} was sent before March 10, 2026.",
        f"12. No message {QUOTE} was sent on March 18, 2026.",
        f"12. The phone does not show that PETROV sent {QUOTE} on March 18, 2026.",
        f"12. The log is missing a message {QUOTE} on March 18, 2026.",
    ],
)
def test_a_negation_before_the_record_makes_an_absence(conn, sentence) -> None:
    r = _row(conn, sentence)
    assert r.status == "absent" and r.links[0].total == 2


@pytest.mark.parametrize(
    ("sentence", "status"),
    [
        (f"12. On March 18, 2026, PETROV told REYES {QUOTE} and had no other contact.", "matches"),
        (f"12. On March 1, 2026, PETROV told REYES {QUOTE} and had no other contact.", "differs"),
    ],
)  # fmt: skip
def test_a_negation_after_the_record_changes_nothing(conn, sentence, status) -> None:
    assert _row(conn, sentence).status == status


def test_a13_paragraph_15s_shape_is_an_absence(conn) -> None:
    """A13 ¶15: the "and" of "between A and B" and the comma before the number end no clause."""
    r = _row(
        conn,
        "12. The TARGET PHONE's records contain no message or call between the TARGET PHONE and "
        "REYES's number, (212) 555-0111, from March 17 through March 18, 2026.",
    )
    assert r.status == "absent" and any(lk.total for lk in r.links)


@pytest.mark.parametrize(
    ("sentence", "status"),
    [
        (f"12. The phone holds no message from REYES, saying {QUOTE}, on March 18, 2026.",
         "absent"),
        (f"12. The phone holds no texts or calls with (212) 555-0111 and no message {QUOTE} on"
         " March 18, 2026.", "absent"),
        # passive: the verb after the negation does not cut it off (fidelity thread)
        ("12. No calls were received from (212) 555-0111 on March 17, 2026.", "absent"),
        (f"12. No message was sent to REYES saying {QUOTE} on March 18, 2026.", "absent"),
    ],
)  # fmt: skip
def test_how_far_a_negation_reaches(conn, sentence, status) -> None:
    assert _row(conn, sentence).status == status


def test_a_row_names_the_one_record_that_is_off(conn) -> None:
    """Two records, one at the stated time: the row does not say none is (fidelity thread)."""
    r = _row(
        conn,
        f"12. On March 18, 2026, PETROV called REYES at (212) 555-0111 and told REYES {QUOTE}.",
    )
    assert r.status == "differs"
    assert r.summary.startswith("Of the records the sentence names, the call with")
    assert "No record the sentence names" not in r.summary


# Claude review and overseer on #394 (2026-12-25): a sentence with a negation Mabillon does not
# read neither matches nor differs, whether it says the record was sent or not.


@pytest.mark.parametrize(
    ("said", "word"),
    [
        # sent
        (f"PETROV did not say who the money was for when he texted REYES {QUOTE}", "not"),
        (f"PETROV never called REYES again after he texted him {QUOTE}", "never"),
        (f"PETROV did not call until he had sent REYES {QUOTE}", "not"),
        (f"PETROV did not say who sent {QUOTE}", "not"),
        (f"PETROV had no answer to his calls and told REYES {QUOTE}", "no"),
        (f"PETROV, who had no job, told REYES {QUOTE}", "no"),
        (f"PETROV with no messages left told REYES {QUOTE}", "no"),
        (f"PETROV couldn't talk, so he told REYES {QUOTE}", "couldn't"),
        # not sent, or not known
        (f"PETROV not once told REYES {QUOTE}", "not"),
        (f"no one after dinner told REYES {QUOTE}", "no"),
        (f"there is no evidence that when he was home PETROV texted REYES {QUOTE}", "no"),
        (f"nobody who knew REYES texted him {QUOTE}", "nobody"),
        (f"the phone does not show that anyone who messaged REYES sent him {QUOTE}", "not"),
        (f"PETROV denied that after lunch he texted REYES {QUOTE}", "denied"),
        (f"PETROV failed to tell REYES {QUOTE}", "failed"),
        (f"without telling REYES {QUOTE} PETROV left", "without"),
        (f"no message was sent after lunch saying {QUOTE}", "no"),
        (f"the message {QUOTE} was never sent", "never"),
        (f"the message {QUOTE} wasn't sent to REYES", "wasn't"),
    ],
)
def test_a_negation_not_read_neither_matches_nor_differs(conn, said, word) -> None:
    for day, where in (
        ("March 18", "within the stated time"),
        ("March 1", "16 days 16 h after it"),
    ):
        r = _row(conn, f"12. On {day}, 2026, {said}.")
        assert r.status == "denial" and STATUS_TEXT[r.status] == "Negation not read"
        assert r.summary.startswith(f'The sentence uses the word "{word}", and Mabillon does not')
        assert f"The record is {where}" in r.summary and r.links[0].total == 2
        assert "1 names a record beside a negation" in timeline_summary([r], Settings())


@pytest.mark.parametrize(
    "said",
    [
        f"PETROV did not text REYES when he got home and never sent {QUOTE}",
        f"PETROV did not send REYES {QUOTE}",
        f"PETROV had never before told REYES {QUOTE}",
        f"there is no record that PETROV texted {QUOTE}",
    ],
)
def test_a_plain_denial_of_the_record_is_still_an_absence(conn, said) -> None:
    assert _row(conn, f"12. On March 18, 2026, {said}.").status == "absent"


def test_an_exhibit_number_is_no_negation(conn) -> None:
    r = _row(conn, f"12. As Exhibit No. 4 shows, on March 1, 2026, PETROV told REYES {QUOTE}.")
    assert r.status == "differs"


def test_a_wrong_weekday_stays_flagged_beside_a_negation_not_read(conn) -> None:
    r = _row(conn, f"12. On Tuesday, March 18, 2026, PETROV failed to tell REYES {QUOTE}.")
    assert r.status == "weekday" and any('uses the word "failed"' in n for n in r.notes)


@pytest.mark.parametrize("when", ["the same month", "two weeks on", "in the days that followed"])
def test_a_distance_with_no_order_word_is_not_flagged(conn, when) -> None:
    r = _row(conn, f"12. REYES was arrested on March 1, 2026, and {when} PETROV told him {QUOTE}.")
    assert r.status == "apart" and "a distance from the stated time" in r.summary


@pytest.mark.parametrize(
    "when",
    [
        "a fortnight later",
        "at a later date",
        "later that month",
        "later in the month",
        "later that same month",
        "later in March",
        "weeks later",
        "some time later",
        "much later",
        "later that year",
    ],
)
def test_later_that_month_is_a_distance_not_read(conn, when) -> None:
    r = _row(conn, f"12. REYES was arrested on March 1, 2026, and {when} PETROV told him {QUOTE}.")
    assert r.status == "apart" and r.links[0].distance
    assert "by a distance Mabillon does not read" in r.summary
    wrong = f"12. REYES was arrested on March 25, 2026, and {when} PETROV told him {QUOTE}."
    assert _row(conn, wrong).status == "order"  # the record is before that date


@pytest.mark.parametrize("when", ["later that day", "later that evening", "later", "then"])
def test_later_that_day_is_still_that_day(conn, when) -> None:
    r = _row(conn, f"12. REYES was arrested on March 1, 2026, and {when} PETROV told him {QUOTE}.")
    assert r.status == "differs"


# Second review of #394 (2026-12-25): words about time, or a denial, anywhere in the record's part
# of the sentence. The record is at 5:40 p.m. on Wednesday, March 18.

ARRESTED = "REYES was arrested on {}, 2026, and {} PETROV told him " + QUOTE


@pytest.mark.parametrize(
    ("sentence", "says"),
    [
        # right, and "Differs" before
        (ARRESTED.format("March 17", "later the next day"), "next day"),
        (ARRESTED.format("March 17", "then, the next day,"), "next day"),
        (ARRESTED.format("March 17", "then on Wednesday"), "Wednesday"),
        (ARRESTED.format("March 17", "an evening later"), "an evening"),
        (ARRESTED.format("March 17", "24 hrs later"), "24 hrs"),
        (ARRESTED.format("March 1", "17 nights later"), "17 nights"),
        (ARRESTED.format("March 1", "two weekends later"), "two weekends"),
        (ARRESTED.format("March 1", "later in the case"), "later in the case"),
        (ARRESTED.format("March 1", "eventually"), "eventually"),
        (
            f"Two hours after a meeting at 3:40 p.m. on March 18, 2026, PETROV told REYES {QUOTE}",
            "Two hours",
        ),
        # wrong, and "Matches" before
        (ARRESTED.format("March 18", "the next day"), "next day"),
        (f"The day after his arrest on March 18, 2026, PETROV told REYES {QUOTE}", "day after"),
        (
            f"Two hours after his arrest at 5:40 p.m. on March 18, 2026, PETROV told him {QUOTE}",
            "Two hours",
        ),
        (f"On March 18, 2026, PETROV told REYES {QUOTE} two days later", "two days"),
        (f"On March 18, 2026, PETROV met a man who two weeks later sent {QUOTE}", "two weeks"),
        # of another event, maybe: not read either
        (
            f"On March 18, 2026, the man who had met PETROV two weeks earlier told him {QUOTE}",
            "two weeks",
        ),
    ],
)
def test_words_about_time_not_read_neither_match_nor_differ(conn, sentence, says) -> None:
    r = _row(conn, f"12. {sentence}.")
    assert r.status == "times" and STATUS_TEXT[r.status] == "Time words not read"
    assert r.summary.startswith(f'The sentence also says "{says}", and Mabillon does not read')
    assert "The record is " in r.summary and r.links[0].total == 2
    assert "1 names a record beside other words about time" in timeline_summary([r], Settings())


@pytest.mark.parametrize(
    "sentence",
    [
        f"On the evening of March 18, 2026, PETROV told REYES {QUOTE}",
        f"In the evening hours of March 18, 2026, PETROV told REYES {QUOTE}",
        f"On Wednesday, March 18, 2026, at 5:40 p.m., PETROV told REYES {QUOTE}",
        ARRESTED.format("March 18", "later that evening"),
        f"On March 18, 2026, in a chat lasting 3 minutes, PETROV told REYES {QUOTE}",
        f"On March 18, 2026, PETROV told REYES {QUOTE} (in English: come tomorrow)",
    ],
)
def test_words_that_keep_the_stated_time_are_read(conn, sentence) -> None:
    assert _row(conn, f"12. {sentence}.").status == "matches"


@pytest.mark.parametrize(
    "said",
    [
        f"the phone holds no messages except {QUOTE}",
        f"PETROV did not only tell REYES {QUOTE}",
        f"PETROV made no calls other than to say {QUOTE}",
        f"PETROV received no calls so he asked REYES {QUOTE}",
        f"PETROV did not send a photo with the message {QUOTE}",
        f"there is no doubt the message {QUOTE} was sent",
        f"PETROV wrote {QUOTE}, which was never sent",
        f"PETROV sent {QUOTE}, but the phone does not hold it",
        f"the message {QUOTE} is missing from the phone",
        f"PETROV told REYES {QUOTE}, not knowing he was watched",
    ],
)
def test_a_denial_turned_round_or_after_the_record_is_not_read(conn, said) -> None:
    for day in ("March 1", "March 18"):
        assert _row(conn, f"12. On {day}, 2026, {said}.").status == "denial"


def test_after_an_event_at_a_clock_time_reads_no_order(conn) -> None:
    r = _row(conn, f"12. After a meeting at 3:40 p.m. on March 18, 2026, PETROV wrote {QUOTE}.")
    assert r.status == "apart" and r.links[0].relation == "unclear"


def test_the_nearest_of_two_records_that_differ_is_named(conn) -> None:
    r = _row(conn, f"12. On March 19, 2026, PETROV called (212) 555-0111 to say {QUOTE}.")
    assert r.status == "differs"
    off = [min(abs(c.delta_s) for c in lk.shown if c.delta_s is not None) for lk in r.links]
    named = r.links[off.index(min(off))].words.strip('"')
    assert len(off) == 2 and named in r.summary


@pytest.mark.parametrize(
    ("sentence", "says"),
    [
        ("On March 18, 2026, PETROV called (212) 555-0111 days later.", "days"),
        (f"On March 17, 2026 minutes passed, then PETROV told REYES {QUOTE}.", "minutes"),
        (f"The March 18, 2026 weekend PETROV told REYES {QUOTE}.", "weekend"),
    ],
)
def test_words_a_date_or_a_record_parts_are_not_printed_as_one(conn, sentence, says) -> None:
    """The row quotes the document, so "called ... days" is never "called days" (fidelity)."""
    r = _row(conn, f"12. {sentence}")
    assert r.links[0].times == says

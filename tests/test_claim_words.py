"""An untested claim's page: what Mabillon picked out of the claim's own words, and the rest."""

from __future__ import annotations

import html
import re
import sqlite3
import time
from types import SimpleNamespace

import pytest

from core.casework import cases
from core.contracts import Claim, ClaimStatus, ClaimType
from core.report import claim_words
from eval import demo
from ui import pages


@pytest.fixture(scope="module")
def conn(tmp_path_factory) -> sqlite3.Connection:
    root = tmp_path_factory.mktemp("words")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    return sqlite3.connect(f"file:{case.db}?mode=ro", uri=True)


def _claim(text: str) -> Claim:
    return Claim(
        id="X1",
        paragraph_id="none",
        text=text,
        claim_type=ClaimType.COMMUNICATION,
        status=ClaimStatus.ACCEPTED,
    )


def _read(conn: sqlite3.Connection, text: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    words = claim_words.read(conn, _claim(text))
    return words.picked, words.rest


def test_a_count_is_not_a_time(conn):
    for text in ("REYES sent ten to twelve texts.", "He sent five of ten texts, half of 6."):
        assert not any(ch in " ".join(_read(conn, text)[0]) for ch in ("ten", "half", "6"))


def test_from_a_day_is_no_span_unless_it_runs_on(conn):
    assert _read(conn, "Records from May 8, 2023 show it.")[0] == ("May 8, 2023",)
    for span in ("from May 8 to May 10, 2023", "from May 8, 2023 onward"):
        assert _read(conn, f"Calls {span} show it.")[0][0].startswith("from May 8")


def test_a_day_before_a_colon_is_a_day(conn):
    text = "PETROV called on the evening of October 17: a call at 9:31 p.m."
    assert _read(conn, text)[0][1:] == ("the evening of October 17", "9:31 p.m.")


def test_a_number_known_by_its_last_four_is_a_number(conn):
    picked, _ = _read(conn, "The 0186 number wrote to a number ending in 0163 1234 times.")
    assert picked == ("0186", "0163")


def test_two_times_stay_two(conn):
    text = "PETROV called a few minutes after 10 AM and one a few minutes after 2 PM."
    assert _read(conn, text)[0][1:] == ("a few minutes after 10 AM", "a few minutes after 2 PM.")


def test_days_that_do_not_follow_each_other_are_picked_out_together(conn):
    """Beside a number or a quote no check reads them, for the claim does not say which day is
    meant (core/timeline/stated.py). They are still its dates."""
    text = "(212) 555-0163 called the phone on November 17 and November 19, 2022, to follow up."
    picked, rest = _read(conn, text)
    assert "November 17 and November 19, 2022" in picked
    assert not any("November" in x or "2022" in x for x in rest)


def test_a_phone_is_picked_by_its_item_number(conn):
    picked, rest = _read(conn, "Item 1 called Item 2, not Item 12.")
    assert picked == ("Item 1", "Item 2")
    assert rest == ("called", "not Item 12")


def test_app_words_need_their_capitals(conn):
    assert _read(conn, "Snapchat-style names on accounts in Teams")[0] == ("Teams",)


def test_every_name_date_app_and_quote_is_listed_as_written_and_the_rest_is_named(conn):
    text = (
        'On March 19, 2026 at 9:14 p.m., PETROV sent "Marc Garage" (212-555-0122) a WhatsApp '
        'message: "dont text me about it", never from the garage.'
    )
    picked, rest = _read(conn, text)
    assert picked == (
        "March 19, 2026 at 9:14 p.m.",
        "PETROV",
        "Marc Garage",
        "212-555-0122",
        "WhatsApp",
        '"dont text me about it"',
    )
    assert rest == ("sent", "message", "never from the garage")


def test_two_names_side_by_side_are_never_joined(conn):
    text = 'The phone stores 212-555-0111 as "Dan P", and "Marcus R" is 212-555-0122.'
    picked, _ = _read(conn, text)
    assert picked == ("212-555-0111", "Dan P", "Marcus R", "212-555-0122")


def test_a_day_named_by_another_event_keeps_the_words_around_it_in_the_rest(conn):
    picked, rest = _read(conn, "The evening before the March 13 events, PETROV wrote to REYES.")
    assert picked == ("The evening before the March 13", "PETROV", "REYES")
    assert rest == ("events", "wrote")


@pytest.mark.parametrize(
    "when",
    [
        "between 7:53 and 8:00 a.m. on March 9, 2026",
        "by 11:55 p.m.",
        "ten minutes after midnight on March 9",
        "no later than March 9, 2026",
        "after the night of March 9",
        "March 9 and 10, 2026",
        "shortly after 8 a.m.",
        "about a quarter to midnight on March 9",
        "a quarter past 9:00 p.m.",
        "around half past nine",
        "half past 9 p.m.",
        "ten minutes to midnight",
        "twenty-five minutes before 8:00 a.m.",
        "about five past eleven",
        "shortly after ten o'clock on March 9",
        "a half hour before noon",
        "half an hour after 9:14 p.m. on March 9",
        "three quarters of an hour before midnight",
        "about 20 minutes to 9 p.m.",
        "a couple of minutes past ten",
        "between nine and ten o'clock",
        "about 9:15 in the morning",
        "eleven o'clock at night on March 9",
        "two hours before noon on March 9",
    ],
)
def test_the_words_that_limit_a_time_stay_with_it(conn, when):
    picked, _ = _read(conn, f"PETROV wrote REYES {when}")
    assert picked == ("PETROV", "REYES", when)


def test_a_long_run_of_such_words_is_read_quickly(conn):
    start = time.monotonic()
    _read(conn, "the morning of " * 400 + "ten minutes " * 400 + "March 9 at 9:14 p.m.")
    assert time.monotonic() - start < 5


def test_quoted_words_keep_their_marks_and_money_its_sign(conn):
    picked, rest = _read(conn, 'PETROV sent "in." and "Dan P," with $189.50 and 45% off.')
    assert picked == ("PETROV", '"in"', "Dan P")
    assert rest == ("sent", "$189.50 and 45% off")


@pytest.mark.parametrize(
    "when",
    [
        "March 9",
        "Monday, March 9",
        "Sunday, March 9",  # which weekday it was depends on the year, so either is a date
        "3/9/26",
        "03/09/2026",
        "9 March 2026",
        "9th of March",
        "March 2026",
        "9:14 p.m.",
        "1840 hrs",
    ],
)
def test_a_date_or_time_is_picked_however_it_is_written(conn, when):
    picked, _ = _read(conn, f"PETROV met REYES, {when}, near the pier.")
    assert picked == ("PETROV", "REYES", when)


def test_an_everyday_word_is_not_an_app_and_a_name_the_case_lacks_is_in_the_rest(conn):
    picked, rest = _read(conn, "PETROV gave the signal to Vincent Tully by the first line.")
    assert picked == ("PETROV",)
    assert rest == ("gave the signal to Vincent Tully by the first line",)


def test_every_word_is_in_one_list_or_the_other(conn):
    plain = claim_words._PLAIN
    for (text,) in conn.execute("SELECT text FROM claims"):
        picked, rest = _read(conn, text)
        listed = " ".join((*picked, *rest)).lower()
        for word in re.findall(r"\w+", text.lower()):
            assert word in plain or word == "s" or word in listed, (word, text)
        for part in (*picked, *rest):
            assert part.strip('"') in " ".join(text.split())


def test_it_reads_no_message_or_call_and_writes_nothing(conn):
    read: set[str] = set()

    def watch(action: int, table: str | None, *_: object) -> int:
        if action == sqlite3.SQLITE_READ:
            read.add(str(table))
        return sqlite3.SQLITE_OK

    before = conn.total_changes
    conn.set_authorizer(watch)
    try:
        _read(conn, "PETROV texted REYES on March 9, 2026.")
    finally:
        conn.set_authorizer(None)
    assert "accounts" in read
    assert not read & {"messages", "calls", "threads", "message_recipients", "attachments"}
    assert conn.total_changes == before


def test_the_page_quotes_the_claims_words_and_says_no_record_settles_it(conn):
    text = "PETROV gave REYES <b>the signal</b> on March 9, 2026."
    raw = pages._claim_words(conn, SimpleNamespace(claim=_claim(text)))
    assert "<b>the signal" not in raw
    cited = [html.unescape(x) for x in re.findall(r"class=['\"]q['\"]>(.*?)</span>", raw)]
    assert cited[:3] == ["PETROV", "REYES", "March 9, 2026"]
    page = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    seen, _, folded = raw.partition("<details")  # one line in view, both lists closed under it
    assert "No record settles this claim" in seen and "PETROV" not in seen
    assert "PETROV" in folded and " open" not in folded.partition(">")[0]
    assert "No record settles this claim, so none is shown here." in page
    assert "Other words in the claim, which it did not pick out:" in page
    assert (
        "All of these words are the claim's own, not findings. Mabillon did not check whether"
        in page
    )
    none = pages._claim_words(conn, SimpleNamespace(claim=_claim("It rained.")))
    assert "could not pick out any name" in none


def test_an_untested_claims_page_has_it_and_a_tested_one_does_not(conn):
    states = pages.claim_states(conn)
    page = pages.Page("t", "expert:T")
    for untested in (True, False):
        for st in [s for s in states if s.untested is untested][:1]:
            assert (
                "What Mabillon picked out of this claim"
                in pages.claim_page(conn, page, st.claim.id)
            ) is untested

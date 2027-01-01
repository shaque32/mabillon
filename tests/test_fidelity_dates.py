"""The citation tracer reads the dates of a government document on its own (day_phrases.py and
doc_times.py): what it reads, and that the product reads the same of thousands of made-up
sentences."""

from __future__ import annotations

import random
import re
from datetime import date

import pytest

from core.timeline.check import clock_change
from core.timeline.stated import read_paragraph
from core.timeline.stated import sentences as product_sentences
from eval.fidelity.day_phrases import DAYS, is_day
from eval.fidelity.doc_times import MIXED, sentences, times_in
from eval.fidelity.exact_words import holds, holds_whole

NY = ["America/New_York"]
APART = "several days that do not follow each other"


def _mine(text: str) -> list[tuple[object, ...]]:
    out = []
    for s in times_in("p", text, {2026}):
        said = " ".join(
            f"The document calls {d:%B} {d.day}, {d.year} a {name}; "
            + ("the calendar agrees." if is_day(name, d) else f"it was a {DAYS[d.weekday()]}.")
            for name, d in dict.fromkeys(s.weekdays)
        )
        why = s.changed(NY) if s.compared else ""
        out.append((s.a, s.b, s.kind, s.start, s.end, s.zone, s.why, s.days, said, why))
    return out


def _products(text: str) -> list[tuple[object, ...]]:
    return [
        (s.start_i, s.end_i, s.kind, s.start, s.end, s.zone)
        + (("" if s.compared else s.note), tuple(s.days), s.weekday_note or "")
        + (clock_change(s, NY) if s.compared else "",)
        for s in read_paragraph("p", 1, 1, None, text, {2026})
    ]


@pytest.mark.parametrize(
    ("phrase", "first", "last"),
    [
        ("March 17 and 18, 2026", (3, 17), (3, 18)),
        ("March 17, 18 and 19, 2026", (3, 17), (3, 19)),
        ("March 17/18, 2026", (3, 17), (3, 18)),
        ("March 17/March 18, 2026", (3, 17), (3, 18)),
        ("March 30, 31 and April 1, 2026", (3, 30), (4, 1)),
        ("the 17th and 18th of March 2026", (3, 17), (3, 18)),
        ("17 March 2026", (3, 17), (3, 17)),
        ("March 20-23, 2026", (3, 20), (3, 23)),
        ("March 5 to April 7, 2026", (3, 5), (4, 7)),
    ],
)
def test_days_of_one_phrase(phrase, first, last) -> None:
    (s,) = times_in("p", f"On {phrase}, ALEX left.", {2026})
    assert s.start and s.end and s.compared
    assert (s.start.month, s.start.day) == first
    assert (s.end.date() - date(2026, *last)).days == 1


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ('On March 17 and 24, 2026, ALEX sent "x y".', APART),
        ("On March 17 and 24, 2026, (212) 555-0122 called.", APART),
        ("From March 5 to March 7 and 9, 2026, ALEX left.", MIXED),
        ("On March 30, 31 and April 2, 2026, ALEX left.", APART),
        ("Between March 5-7, 2026 and March 9-11, 2026, ALEX left.", MIXED),
        ("At 9 p.m. on March 17 and 18, 2026, ALEX left.", "one time of day for several days"),
        ("On February 30 and 31, 2026, ALEX left.", "not a calendar date"),
    ],
)
def test_days_that_are_no_one_time(text, why) -> None:
    (s,) = times_in("p", text, {2026})
    assert not s.compared and s.why.startswith(why)
    assert bool(s.days) is (why == APART)


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ('Messages from March 17 and 24, 2026 include "call me back".', 0),
        ('Between March 17 or 24, 2026 he wrote "call me back".', 0),
        ('Between March 17 and 24, 2026 he wrote "call me back".', 8),
        ("In 2026, on March 17 and 18 SMITH called.", 2),
        ("In 2026, on March 17 and 18 WhatsApp calls were logged.", 1),
        ("In 2026, on March 17 and 12 Signal voice messages were sent.", 1),
    ],
)
def test_days_apart_are_no_range_and_a_count_is_no_day(text, days) -> None:
    (s,) = times_in("p", text, {2026})
    assert (s.start and s.end and (s.end - s.start).days or 0) == days


def test_some_of_a_months_messages_are_no_date() -> None:
    for said in ("12 of April's messages from 2026", "12 of April 2026's messages"):
        assert times_in("p", f"Agents reviewed {said}.", {2026}) == []


def test_days_that_name_no_one_record_are_a_time_each() -> None:
    assert len(times_in("p", "On March 6 and March 9, 2026, ALEX left.", {2026})) == 2
    assert len(times_in("p", 'On March 6 and March 9, 2026, "he left".', {2026})) == 1


MONTHS = ["January", "March", "March", "April", "May", "November", "Mar.", "Nov.", "Sept."]
AMONG = [" and ", " and ", ", ", ", and ", " or ", "-", " to ", " through ", " & "]
LEADS = ["On ", "On ", "on or about ", "Between ", "From ", "After ", "Before ", "Until ", "In "]
ENDS = [' ALEX sent "bring the red bag".', " ALEX left.", " (212) 555-0122 called.",
        " he, per Det. Cole, left.", ' Ex. 4 shows "x y".']  # fmt: skip
# after a date with no year: what may be counted, or a month whose messages are
AFTER = [
    *(" WhatsApp calls were logged", " Signal voice messages were sent", " SMITH called"),
    *(" Samsung Galaxy phones came", " Bo Reyes was there", " texts were sent", " he left"),
    "'s texts",
]
SHORTENED = [
    *("in Tenn. SMITH left", "at 9 pm. Then he left", "with Mr. Cole", "by R. Bell", "at Ex. 4"),
    *("on Feb. 3", "in the Cash App. ALEX left", "on Main St. BO left", "at Blvd. 5"),
]
CLOCKS = ["1:30 a.m.", "2:30 a.m.", "9 p.m.", "about 2:10 a.m.", "1:30 a.m. EST", "2:00 a.m. ET"]


def _date(r: random.Random) -> str:
    def day() -> str:
        n = r.choice([1, 7, 8, 16, 17, 18, 19, 20, 24, 30, 31])
        return f"{n}{'st' if n in (1, 31) else 'th'}" if r.random() < 0.15 else str(n)

    lead = r.choice([""] * 5 + ["Tuesday, ", "Sunday, "])
    if r.random() < 0.25:
        more = r.choice(["", "", f"{r.choice([' and ', '-', ' to '])}{day()}"])
        of = r.choice([" ", " of "])
        return f"{lead}{day()}{more}{of}{r.choice(MONTHS)}{r.choice([' 2026', ', 2026'])}"
    more = r.choice(["", "", "", f"{r.choice(AMONG)}{day()}", f", {day()}, {day()}"])
    year = r.choice([", 2026", ", 2026", " 2026", ", 2025"])
    return f"{lead}{r.choice(MONTHS)} {day()}{more}{year}"


def test_random_dates_are_read_the_same() -> None:
    r = random.Random(12)  # noqa: S311 - test data
    read = 0
    for _ in range(3000):
        if r.random() < 0.25:
            text = f"At {r.choice(CLOCKS)} on {_date(r)}"
        else:
            text = r.choice(LEADS) + _date(r)
            if r.random() < 0.4:
                text += r.choice([*AMONG, " and on ", " when "]) + _date(r)
        text += "," + r.choice(ENDS)
        if r.random() < 0.3:
            text += f" It was 5 lbs. on {_date(r)}. Then he left."
        assert _mine(text) == _products(text), text
        assert sentences(text) == product_sentences(text), text
        text += f" He was {r.choice(SHORTENED)}. {r.choice(SHORTENED)}."
        assert sentences(text, apart=True) == product_sentences(text, cut_in_doubt=True), text
        read += sum(s.compared for s in times_in("p", text, {2026}))
    assert read > 2000


def test_random_dates_with_no_year_are_read_the_same() -> None:
    r = random.Random(13)  # noqa: S311 - test data
    read = 0
    for _ in range(3000):
        said = re.sub(r",? 202\d$", r.choice(["", "", " 2026"]), _date(r))
        said = re.sub(r"(-\d+)(?:st|th)", r"\1", said)  # the product cites "March 1-30" of "1-30th"
        lead = r.choice([*LEADS, "Agents read ", "Agents read the "])
        text = f"In 2026, {lead}{said}{r.choice(AFTER)}."
        assert _mine(text) == _products(text), text
        read += len(_mine(text))
    assert read > 2000


def test_quoted_words_are_held_as_written() -> None:
    assert holds("so I said \u201cbring  it\u201d now", '"bring it" now')
    assert not holds("bring the bags", "bring the bag")
    assert not holds("pay me 1,500 now", "pay me 1")
    assert holds_whole("ok. bring the red bag, then go", "bring the red bag")
    assert holds_whole("bring the red bag\nthen go", "bring the red bag")
    assert not holds_whole("bring the red bag then go", "bring the red bag")


@pytest.mark.parametrize("year", ["0001", "9999"])
def test_a_year_with_no_day_beside_it_is_not_read(year) -> None:
    for text in (f"On March 3, {year}, ALEX left.", f"On March 3 and 4, {year}, ALEX left."):
        assert [x[6] for x in _mine(text)] == [f"the year {year}; not read"]
        assert _mine(text) == _products(text)

"""Every word of a claim is read by a check, or the claim is not decided by code
(core/audit/whole_claim.py, core/audit/range_words.py; finds R1, R2, R3, R5, W1, W2, W6, W10 to
W15, W22 and W25 of the 2026-12-30 bug hunt). Every record and name is invented; the model is
scripted."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from core import pipeline
from core.audit import range_words, whole_claim
from core.audit.assumption_filler import (
    _DATE_TIMES,
    LONGER,
    MANY_RANGES,
    NOT_ANSWERED,
    NOT_READ,
    ON_THE_EDGE,
    LocalAssumptionFiller,
    duration_range,
)
from core.audit.assumptions import (
    TemplateAssumptionBuilder,
    instantiate,
    is_unread_event,
)
from core.audit.checks import CHECKS, run_checks
from core.audit.checks.nearest import NearestRecordCheck
from core.audit.rules import decide_verdict
from core.contracts import Assumption, CheckResult, ClaimType, TimeWindow, Verdict
from tests.checks.helpers import stipulate
from tests.fake_model import FakeModel
from tests.test_affidavit_wording import claim, proposal
from tests.test_people_accounts_calls import HIS, MINE, NUM, REYES, THIRD
from tests.test_people_accounts_calls import case as phone_case
from tests.test_told_or_typed import DAY, LATER, QUOTE, audit, case
from ui import log_words

YES, NO, OPEN = Verdict.SUPPORTED, Verdict.CONTRADICTED, Verdict.UNPROVEN
Q = f'"{QUOTE}"'
ON = "On June 2, 2026,"
WHOLE_DAY = ("June 2, 2026", f"{DAY}T00:00", "2026-06-03T00:00")
BOTH = ("Marcus Reyes", "DIAZ")


def ask(
    conn: sqlite3.Connection,
    text: str,
    kind: ClaimType = ClaimType.ABSENCE,
    template: str = "no_contact",
    window: tuple[str, str, str] | None = WHOLE_DAY,
    para: str | None = None,
    **change,
) -> tuple[Verdict, str]:
    """The verdict of a claim on one scripted row, by the checks alone, and what was refused."""
    if template == "no_contact" and "phones" not in change:
        # the phone's side of its calls is its one owner's
        stipulate(conn, "person:diaz", "DIAZ", "d")
    if window is not None:
        words, start, end = window
        change["window"] = {"as_written": words, "start": start, "end": end, "zone": "phone"}
    item = proposal(template, **{"people": list(BOTH), "quoted_text": "", **change}).model_dump()
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": [item]})),
        conn,
        template="{claim} {paragraph} {templates} {channels}",
    )
    c = claim(text, kind)
    if para is not None:
        conn.execute(
            "INSERT INTO sources VALUES ('g1','govdoc','full_extraction','not_applicable','a','1',"
            "NULL,NULL,NULL,'2026-07-01T00:00:00Z')"
        )
        conn.execute("INSERT INTO govdocs VALUES ('g1','g1','Affidavit','affidavit')")
        conn.execute(
            "INSERT INTO govdoc_paragraphs VALUES ('p0','g1',1,1,NULL,0,?,?,0)", (len(para), para)
        )
        c = c.model_copy(update={"paragraph_id": "p0"})
    made = TemplateAssumptionBuilder(filler).build(c)
    checks = [r for a in made for r in run_checks(a, conn)]
    verdict = decide_verdict(c, made, [], checks, [], "run:t").verdict
    return verdict, " ".join(d.reason for d in filler.drops)


def _made(conn: sqlite3.Connection, text: str) -> list[Assumption]:
    """The assumptions of a claim that quotes the message, from two scripted rows."""
    words, start, end = WHOLE_DAY
    window = {"as_written": words, "start": start, "end": end, "zone": "phone"}
    items = [
        proposal("sender", people=["Marcus Reyes"], quoted_text=QUOTE).model_dump(),
        proposal("record_time", people=list(BOTH), quoted_text=QUOTE, window=window).model_dump(),
    ]
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": items})),
        conn,
        template="{claim} {paragraph} {templates} {channels}",
    )
    return TemplateAssumptionBuilder(filler).build(claim(text, ClaimType.COMMUNICATION))


# -- messages: what the claim says beside the words, who wrote them and the day -------------------


@pytest.mark.parametrize(
    "text",
    [
        f"{ON} Marcus Reyes told DIAZ, {Q}.",
        f"{ON} Marcus Reyes sent {Q} to DIAZ.",
        f"{ON} Marcus Reyes sent DIAZ the message {Q}.",
        f"{ON} Marcus Reyes sent {Q} to DIAZ on Signal.",
        f"Before June 5, 2026, Marcus Reyes sent {Q} to DIAZ.",
        f"That day, June 2, 2026, Marcus Reyes sent {Q} to DIAZ.",
        f"{ON} Marcus Reyes sent {Q} to DIAZ from (212) 555-1110.",
    ],
)
def test_a_claim_whose_every_word_is_read_is_still_decided(text: str):
    words = ("Before June 5, 2026", ("2026-01-01T00:00", "2026-06-05T00:00"))
    more = {"words": words[0], "hours": words[1]} if text.startswith("Before") else {}
    assert audit(case(DAY, None), text, who=BOTH, **more)[0] is YES


@pytest.mark.parametrize(
    ("text", "unread"),
    [
        # a number, an account or a name no record holds (W10, W11)
        (f"Marcus Reyes sent {Q} from (646) 555-0177.", "(646) 555-0177"),
        (f"Marcus Reyes, using @bluejay, sent {Q}.", "@bluejay"),
        # somebody or something the claim only points at
        (f"Marcus Reyes sent him {Q}.", "him"),
        (f"Marcus Reyes sent {Q} from that account.", "that account"),
        (f"Marcus Reyes sent {Q} on that app.", "that app"),
        (f"Marcus Reyes sent {Q} from that phone.", "that phone"),
        (f"Marcus Reyes sent a message to the user: {Q}.", "the user"),
        # another kind of message, or words that were spoken
        (f"Marcus Reyes said {Q} by cellular phone.", "by cellular phone"),
        (f"Marcus Reyes sent {Q} by DM.", "by DM"),
        (f"Marcus Reyes sent a cellular text, {Q}.", "cellular text"),
    ],
)
def test_a_word_no_check_read_leaves_a_message_claim_not_tested(text: str, unread: str):
    verdict, why = ask(case(DAY, None), text, ClaimType.COMMUNICATION, "sender", None,
                       people=["Marcus Reyes"], quoted_text=QUOTE)  # fmt: skip
    assert verdict is OPEN
    assert "not tested, because no check read these words of the claim:" in why, why
    assert unread in why


@pytest.mark.parametrize("more", ['to "Lou"', "about the van", "on a video call", "to several men"])
def test_words_that_are_no_check_s_never_pass_for_the_checks_alone(more: str):
    text = f"Marcus Reyes sent {Q} {more}."
    said = {"people": ["Marcus Reyes"], "quoted_text": QUOTE}
    assert ask(case(DAY, None), text, ClaimType.COMMUNICATION, "sender", None, **said)[0] is OPEN


@pytest.mark.parametrize("phone", ["using Item 1, sent", "used Item 1 to send"])
def test_a_phone_that_is_not_the_writers_turns_the_claim(phone: str):
    # the message was found on Item 1, DIAZ's phone; it was not sent from it
    text = f"{ON} Marcus Reyes, {phone} {Q} to DIAZ."
    assert audit(case(DAY, None), text, who=BOTH)[0] is OPEN


@pytest.mark.parametrize(
    "text",
    [
        f"{ON} DIAZ's text log says {Q}.",
        f"In DIAZ's Signal messages was {Q}.",
        f"{ON} DIAZ sent a message to a user and the user said {Q}.",
        f"{ON} DIAZ's messages read {Q}.",
    ],
)
def test_words_that_may_be_the_other_sides_never_contradict(text: str):
    # Marcus Reyes wrote them to DIAZ, so a row that takes DIAZ for the writer fails
    assert audit(case(DAY, None), text, who=("DIAZ",))[0] is OPEN


def test_a_plain_claim_another_wrote_the_words_is_still_contradicted():
    text = f"{ON} DIAZ sent the words {Q} to Marcus Reyes."
    assert audit(case(DAY, None), text, who=("DIAZ", "Marcus Reyes"))[0] is NO


# -- when -----------------------------------------------------------------------------------------


def test_a_message_after_the_day_contradicts_before_wherever_the_search_began():
    text = f"Before June 5, 2026, Marcus Reyes sent {Q} to DIAZ."
    hours = ("2026-01-01T00:00", "2026-06-05T00:00")
    got = audit(case(LATER, None), text, who=BOTH, words="Before June 5, 2026", hours=hours)
    assert got[0] is NO


@pytest.mark.parametrize(
    ("words", "start", "end"),
    [
        ("On June 2, 2026, before 4:00 p.m.", f"{DAY}T00:00", f"{DAY}T16:01"),
        ("On June 2, 2026, after 4:00 p.m.", f"{DAY}T16:01", "2026-06-03T00:00"),
    ],
)
def test_the_minute_a_clock_time_names_decides_nothing_alone(words, start, end):
    conn = case(DAY, None)
    conn.execute("UPDATE messages SET ts_utc = '2026-06-02T16:00:30Z'")
    text = f"{words}, Marcus Reyes sent {Q} to DIAZ."
    assert audit(conn, text, who=BOTH, words=words, hours=(start, end))[0] is OPEN


@pytest.mark.parametrize(
    ("since", "window"),
    [
        ("since June 2, 2026", (f"{DAY}T00:00", "2026-12-01T00:00")),
        ("from May 1 until June 2, 2026", ("2026-05-01T00:00", "2026-06-03T00:00")),
    ],
)
def test_a_record_on_the_day_that_opens_or_ends_no_contact_does_not_contradict(since, window):
    conn = case(DAY, None)
    text = f"Marcus Reyes and DIAZ had no contact {since}."
    assert ask(conn, text, window=(since, *window))[0] is OPEN


def test_a_first_contact_in_a_range_is_not_contradicted_by_one_inside_it():
    said = "between June 1 and June 4, 2026"
    text = f"Marcus Reyes and DIAZ first made contact {said}."
    window = (said, "2026-06-01T00:00", "2026-06-05T00:00")
    assert ask(case(DAY, None), text, window=window)[0] is OPEN


@pytest.mark.parametrize(
    "said",
    [
        "Marcus Reyes lived at 2026 Elm Street.",
        "Marcus Reyes was seen at 2026 hours.",
        "Marcus Reyes paid $2026.",
        "Marcus Reyes used (646) 555-2026.",
    ],
)
def test_four_digits_that_are_no_year_give_a_date_none(said: str):
    from core.audit.assumption_filler import _stated_years

    assert _stated_years(said) == set()
    assert _stated_years("On June 2, 2026, agents met. In 2025 they had not.") == {2026, 2025}


@pytest.mark.parametrize(
    "other",
    [
        "After the 2025 seizure, agents watched.",
        "Agents seized a van on 2025-05-30.",
        "On May 30, 2025 District Court Judge Kim signed a warrant.",
        "On May 30, 2025 messages were seized.",
        "The 2025 investigation went on.",
    ],
)
def test_a_day_with_no_year_is_not_read_where_the_document_writes_two(other: str):
    from core.audit.assumption_filler import _stated_years, stated_windows

    para = f"{other} Agents arrested DIAZ on March 3, 2026."
    assert _stated_years(para) == {2025, 2026}
    assert stated_windows("On June 2, Marcus Reyes told DIAZ,", para) is None


NO_YEAR = ("June 2", f"{DAY}T00:00", "2026-06-03T00:00")


@pytest.mark.parametrize(
    ("other", "read"),
    [
        ("In 2025, agents seized a van.", False),
        ("After the 2025 seizure, agents watched.", False),
        ("Agents seized a van on 2025-05-30.", False),
        ("In 2019, agents seized a van.", False),  # not only the year before or after
        ("Agents seized a van.", True),
        ("In 2026, agents seized a van.", True),
    ],
)
def test_two_years_in_the_document_decide_nothing_whatever_the_phones_hold(other: str, read: bool):
    """The phone holds records of June 2026 alone, so no record speaks for the other year."""
    para = f"{other} Agents arrested DIAZ on March 3, 2026."
    said = f"On June 2, Marcus Reyes told DIAZ, {Q}."
    row = {"window": NO_YEAR, "para": para, "quoted_text": QUOTE}
    got, why = ask(case(DAY, None), said, ClaimType.TIMING, "record_time", **row)
    assert got is (YES if read else OPEN), why
    assert (f'{NOT_READ}"June 2"' in why) is not read
    said = "Marcus Reyes and DIAZ had no contact on June 2."
    got, why = ask(case(DAY, None), said, window=NO_YEAR, para=para)
    assert got is (NO if read else OPEN), why
    assert (f'{NOT_READ}"June 2"' in why) is not read


UNNUMBERED = ["last year", "the previous year", "the prior year", "a year earlier",
              "the year before", "two years ago"]  # fmt: skip
OTHER_YEAR = [
    "FY2025", "CY2025", "FY 2025", "FY25", "FY-25", "FY 25", "FY'25", "FY\u201925", "Fy25",
    "SFY25", "SFY2025", "fiscal year 2025", "fiscal year 25", "2025Q3", "Q3-2025", "Q3 2025",
    "Q3'25", "Q3 25", "3Q25", "1H25", "2025H1", "Q3FY25", "'25", "\u201925", "\u201825",
    "May '25", "spring '25", "the 2025 seizure", "2025-05-30", "2025.05.30", "20250530",
    "5/30/2025", "5/30/25", "05-30-25", "30.05.25", "5.30.25", "30.05.2025", "25-05-30",
    "30 May 2025", "30 May 25", "30-May-25", "30MAY2025", "30MAY25", "May 30, 25", "May 30 '25",
    "May 2025", "May-25", "2025/2026", "2025-26", "25-26", "25/26", "23-25", "5/30/25-6/2/25",
    "FY25-26", "mid-2025", "2025\u5e74", "\uff12\uff10\uff12\uff15", "twenty twenty-five",
    "in two thousand twenty-five", "MMXXV", "2:25-mj-00042", "25-cr-00123", "Case No. 2025-CR-1",
    "a report of 2025", "Report 2025-05-30", "Report 5/30/25", "Report 30MAY25",
    "Report 20250530", "Report 2025/05/30", "Report 2025.05.30", "Exhibit 2025/5/3",
    "Badge 2025.5.3", "Exhibit 2025/05", "Report 2025 May 30", "the 2025 Ford County seizure",
    "5'11\" tall, FY25", *UNNUMBERED,
]  # fmt: skip


@pytest.mark.parametrize("held", [(2026,), (2025,), (2025, 2026)])
@pytest.mark.parametrize("read_as", [2025, 2026])
@pytest.mark.parametrize("written", OTHER_YEAR)
def test_no_way_to_write_a_second_year_is_passed_over(written: str, read_as: int, held):
    """Two claims on a day with no year, whichever year the model reads and the phone holds."""
    para = f"Agents watched ({written}). Agents arrested DIAZ on March 3, 2026."
    window = ("June 2", f"{read_as}-06-02T00:00", f"{read_as}-06-03T00:00")
    for text, row in (
        (f"On June 2, Marcus Reyes told DIAZ, {Q}.",
         {"kind": ClaimType.TIMING, "template": "record_time", "quoted_text": QUOTE}),
        ("Marcus Reyes and DIAZ had no contact on June 2.", {}),
    ):  # fmt: skip
        conn = case(f"{held[0]}-06-02", None)
        if len(held) == 2:
            conn.execute(
                "INSERT INTO messages (id,source_id,locator,thread_id,sender_account_id,direction,"
                "ts_utc,body) VALUES ('m2','s','x','t','a:reyes','incoming',"
                "'2026-06-02T16:00:00Z',?)",
                (QUOTE,),
            )
            conn.execute("INSERT INTO message_recipients VALUES ('m2','a:diaz',NULL)")
        got, why = ask(conn, text, window=window, para=para, **row)
        assert got is OPEN, why
        # a year the paragraph never writes as a number is refused before this check
        if read_as == 2026 or written not in UNNUMBERED:
            assert f'{NOT_READ}"June 2"' in why, why


@pytest.mark.parametrize(
    "written",
    [
     "2026", "FY2026", "'26", "2026-03-01", "3/1/26", "2025 Elm Street", "at 2025 hours",
     "2025hrs", "$2025", "(646) 555-2025", "@dave2025", "dave2025@example.com", "Room 25",
     'he wrote "back in \u201925"', "the men's 25 messages", "30MAY26", "twenty twenty-six",
     "MMXXVI", "20260530", "3:26-cr-00100", "DOB 05/30/1985", "DOB: 5/30/85",
     "D.O.B. 30 May 1985", "date of birth is May 30, 1985", "born 1985", "born on May 30, 1985",
     "a 2019 Honda Civic", "a silver 2019 Ford F-150", "a Colt 1911 pistol", "an M1911",
     "Badge #2025", "badge number 1987", "a 2019 Glock 19", "a model 1911", "30-May-26",
     "an MM building", "Report No. 2024-117", "Exhibit 2025", "Room 2025", "Suite 2010",
     "5'11\" tall", "10-11 p.m.", "12-13 people", "20-25 calls", "10.0.25.25", "Apt. 25",
     "twenty five men", "twenty-five men", "IMEI 352025123456789",
],
)  # fmt: skip
def test_one_year_is_still_read_beside_it(written: str):
    para = f"Agents watched ({written}). Agents arrested DIAZ on March 3, 2026."
    text = f"On June 2, Marcus Reyes told DIAZ, {Q}."
    row = {"window": NO_YEAR, "para": para, "quoted_text": QUOTE}
    got, why = ask(case(DAY, None), text, ClaimType.TIMING, "record_time", **row)
    assert got is YES, why


@pytest.mark.parametrize(
    ("said", "start", "end"),
    [
        ("Shortly after 9 p.m. on June 2", f"{DAY}T21:00", f"{DAY}T21:15"),
        ("Shortly before 9 p.m. on June 2", f"{DAY}T20:45", f"{DAY}T21:00"),
        ("At midnight on June 2", f"{DAY}T00:00", f"{DAY}T00:01"),
        ("On the night of June 2, at 1:30 a.m.", f"{DAY}T01:30", f"{DAY}T01:31"),
        ("At about 9 p.m. on June 2", f"{DAY}T21:00", f"{DAY}T21:01"),
        ("On or about June 2", f"{DAY}T00:00", "2026-06-03T00:00"),
        ("Between May 30 and June 2", "2026-05-30T00:00", "2026-06-03T00:00"),
        ("Before June 2", "2026-01-01T00:00", f"{DAY}T00:00"),
    ],
)
@pytest.mark.parametrize("two", [True, False])
def test_a_loose_time_on_a_day_with_no_year_is_read_in_the_one_year(said, start, end, two: bool):
    """The message was sent on June 12, so the claim is wrong in the year it states."""
    conn = case(DAY, None)
    conn.execute("UPDATE messages SET ts_utc = '2026-06-12T21:05:00Z'")
    para = f"{'The investigation began in 2025. ' if two else ''}The records were seized in 2026."
    row = {"window": (said, start, end), "para": para, "quoted_text": QUOTE}
    text = f"{said}, Marcus Reyes sent DIAZ {Q}."
    got, why = ask(conn, text, ClaimType.TIMING, "record_time", **row)
    # a record days off "on or about" a day is the expert's, whatever the year (`about_a_day`)
    assert got is (OPEN if two or said.startswith("On or about") else NO), why
    assert (NOT_READ in why and "June 2" in why) is two, why


def test_a_first_contact_between_two_days_with_no_year_names_them_as_such():
    utc = {"tz": "UTC", "raw": "x"}
    start, end = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 6, 1, tzinfo=UTC)
    window = TimeWindow(start_utc=start, end_utc=end, **utc)
    for text, no_year in (
        ("DIAZ first made contact between June 1 and June 3.", True),
        ("DIAZ first made contact between June 1, 2026 and June 3, 2026.", False),
    ):
        got = range_words.held(text, window, _DATE_TIMES, until=True)
        assert got.used and bool(got.no_year) is no_year


@pytest.mark.parametrize(
    ("said", "end", "at", "verdict"),
    [
        # each "about" is its own end's: 9 to 30 minutes off it is open, further is wrong
        ("Between approximately 9:00 and 9:05 p.m.", "21:05", "20:32", OPEN),
        ("Between approximately 9:00 and 9:05 p.m.", "21:05", "20:25", NO),
        ("Between approximately 9:00 and 9:05 p.m.", "21:05", "21:33", OPEN),
        ("Between approximately 9:00 and 9:05 p.m.", "21:05", "21:40", NO),
        ("Between approximately 9 and 9:05 p.m.", "21:06", "20:32", OPEN),
        ("Between 9:00 and about 9:10 p.m.", "21:10", "20:45", NO),
        ("Between 9:00 and about 9:10 p.m.", "21:10", "21:35", OPEN),
        ("Between 9:00 and 9:10 p.m.", "21:10", "20:45", NO),
        ("At about 9:00 p.m.", "21:01", "20:32", OPEN),
        ("At about 9:00 p.m.", "21:01", "21:29", OPEN),
        ("Between approximately 9:00 and 9:05 p.m.", "21:05", "21:02", YES),
    ],
)
def test_an_about_belongs_to_its_own_end(said: str, end: str, at: str, verdict: Verdict):
    conn = case(DAY, None)
    conn.execute("UPDATE messages SET ts_utc = ?", (f"{DAY}T{at}:00Z",))
    words = f"{said} on June 2, 2026"
    row = {"window": (words, f"{DAY}T21:00", f"{DAY}T{end}"), "quoted_text": QUOTE}
    text = f"{words}, Marcus Reyes sent DIAZ {Q}."
    got, why = ask(conn, text, ClaimType.TIMING, "record_time", **row)
    assert got is verdict, why


def test_a_date_written_year_first_gives_its_year():
    para = "Agents arrested DIAZ on 2026-03-03."
    row = {"window": NO_YEAR, "para": para, "quoted_text": QUOTE}
    text = f"On June 2, Marcus Reyes told DIAZ, {Q}."
    got, why = ask(case(DAY, None), text, ClaimType.TIMING, "record_time", **row)
    assert got is YES, why


@pytest.mark.parametrize(
    "other",
    ["DIAZ lived at 2025 Elm Street.", "He was seen at 2025 hours.", "He paid $2025.",
     "He used (646) 555-2025."],
)  # fmt: skip
def test_a_number_that_is_no_year_beside_one_that_is(other: str):
    from core.audit.assumption_filler import _stated_years

    assert _stated_years(f"{other} Agents arrested DIAZ on March 3, 2026.") == {2026}


# -- absences and counts --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        f"{ON} Marcus Reyes and DIAZ had no contact.",
        f"{ON} Marcus Reyes and DIAZ had no contact whatsoever.",
        f"{ON} there was no contact of any kind between Marcus Reyes and DIAZ.",
        f"{ON} Marcus Reyes and DIAZ had no communication by any means.",
    ],
)
def test_a_plain_no_contact_is_still_contradicted_by_a_message(text: str):
    assert ask(case(DAY, None), text)[0] is NO


@pytest.mark.parametrize(
    "text",
    [
        f"{ON} Marcus Reyes and DIAZ had no contact by video.",
        f"{ON} Marcus Reyes and DIAZ had no contact through an app.",
        f"{ON} Marcus Reyes and DIAZ had no contact with the user.",
        f"{ON} Marcus Reyes and DIAZ had no contact on Telegram.",
        f"{ON} Marcus Reyes and DIAZ had no contact in the evening.",
        f"{ON} Marcus Reyes had no contact with DIAZ on Item 1.",
    ],
)
def test_no_contact_narrowed_by_an_unread_word_is_never_contradicted(text: str):
    assert ask(case(DAY, None), text)[0] is OPEN


@pytest.mark.parametrize("more", ["", " and the user", " on March 3", " by video"])
def test_a_count_reads_every_word_beside_it(more: str):
    text = f"{ON} Marcus Reyes and DIAZ{more} exchanged at least two Signal messages on Item 1."
    conn = case(DAY, None)  # "exchanged": one message each way
    conn.execute(
        "INSERT INTO messages (id,source_id,locator,thread_id,sender_account_id,direction,ts_utc,"
        "body) VALUES ('m2','s','y','t','a:diaz','outgoing','2026-06-02T17:00:00Z','ok')"
    )
    conn.execute("INSERT INTO message_recipients VALUES ('m2','a:reyes',NULL)")
    verdict, _ = ask(conn, text, ClaimType.COUNT, "message_count", channels=["Signal"],
                     phones=["Item 1"], count={"value": 2})  # fmt: skip
    assert verdict is (OPEN if more else YES)


# -- calls ----------------------------------------------------------------------------------------


def _call(change: str = "", kind: str | None = None) -> sqlite3.Connection:
    conn = case(LATER, DAY)
    conn.execute("UPDATE calls SET app = 'Phone'")
    if change:
        conn.execute(f"UPDATE calls SET {change}")
    if kind:
        conn.execute("INSERT INTO call_kinds VALUES ('c1', ?, ?)", (kind, kind))
    return conn


SPOKE = f"{ON} Marcus Reyes and DIAZ spoke by phone."


def test_the_no_answered_call_line_names_the_app():
    text = f"{ON} Marcus Reyes and DIAZ had a Signal call."
    row = {"channels": ["call", "Signal"]}
    got, why = ask(_call("duration_s = 130"), text, ClaimType.TIMING, "record_time", **row)
    assert got is OPEN and NOT_ANSWERED.format("Signal ") in why, why


@pytest.mark.parametrize("change", ["duration_s = 0", "direction = 'missed', duration_s = 0"])
def test_spoke_needs_a_call_that_was_answered(change: str):
    # W2: a missed call does not show that two people spoke
    verdict, why = ask(_call(change), SPOKE, ClaimType.COMMUNICATION, "record_time",
                       channels=["call"])  # fmt: skip
    assert verdict is OPEN
    assert NOT_ANSWERED.format("") in why


def test_a_voicemail_is_no_talk():
    verdict, why = ask(_call(kind="voicemail"), SPOKE, ClaimType.COMMUNICATION, "record_time",
                       channels=["call"])  # fmt: skip
    assert verdict is OPEN
    assert NOT_ANSWERED.format("") in why


@pytest.mark.parametrize(
    "bound", ["no more than five", "not more than five", "no fewer than five", "no less than five"]
)
def test_a_bound_the_count_reads_is_read(bound: str):
    text = f"{ON} Marcus Reyes and DIAZ exchanged {bound} Signal messages on Item 1."
    row = {"channels": ["Signal"], "phones": ["Item 1"], "count": {"value": 5}}
    assert ask(case(DAY, None), text, ClaimType.COUNT, "message_count", **row) == (OPEN, "")
    text = f"{ON} Marcus Reyes and DIAZ exchanged five Signal messages on Item 1, and no calls."
    assert ask(case(DAY, None), text, ClaimType.COUNT, "message_count", **row)[1]


def test_a_record_in_the_last_minute_named_is_the_reason():
    conn = case(DAY, None)
    conn.execute("UPDATE messages SET ts_utc = '2026-06-02T22:00:30Z'")
    text = f"{ON} between 9 and 10 p.m., Marcus Reyes told DIAZ, {Q}."
    hours = (f"{DAY}T21:00", f"{DAY}T22:00:59")
    said = "June 2, 2026, between 9 and 10 p.m."
    verdict, why = audit(conn, text, time_names=BOTH, words=said, hours=hours)
    assert verdict is OPEN
    assert f'{ON_THE_EDGE.format("minute")}"10 p.m."' in why
    assert NOT_READ not in why


def test_a_claim_whose_records_were_searched_says_so():
    text = f"{ON} the call between Marcus Reyes and DIAZ lasted two hours."
    row = {"channels": ["call"], "duration": {"as_written": "two hours"}}
    longer = ask(_call("duration_s = 8000"), text, ClaimType.TIMING, "record_time", **row)[1]
    spoke = ask(_call("duration_s = 0"), SPOKE, ClaimType.COMMUNICATION, "record_time",
                channels=["call"])[1]  # fmt: skip
    asked = {"people": ["Marcus Reyes"], "quoted_text": QUOTE}
    unread = ask(case(DAY, None), f"Marcus Reyes sent him {Q}.", ClaimType.COMMUNICATION,
                 "sender", None, **asked)[1]  # fmt: skip
    for why in (longer, spoke, unread):
        said = pipeline.not_tested_reason(["no person", why])
        assert said.startswith(f"{pipeline.UNSETTLED} Refused: {why}"), said
        assert "no record was searched" not in said
    assert pipeline.UNSETTLED in log_words._UNTESTED


# -- a reply, a rounded length, a time that is about ---------------------------------------------


def _earlier(at: str | None, writer: str = "a:diaz") -> sqlite3.Connection:
    """The message, and maybe one before it in the same conversation."""
    conn = case(DAY, None)
    if at is not None:
        conn.execute(
            "INSERT INTO messages (id,source_id,locator,thread_id,sender_account_id,direction,"
            "ts_utc,body) VALUES ('m0','s','y','t',?,'outgoing',?,'you up?')",
            (writer, at),
        )
    return conn


@pytest.mark.parametrize("said", ["replied to DIAZ", "wrote back to DIAZ", "responded to DIAZ"])
@pytest.mark.parametrize(
    ("at", "writer", "verdict"),
    [
        ("2026-06-02T15:00:00Z", "a:diaz", YES),
        ("2026-06-01T17:00:00Z", "a:diaz", YES),  # the day before, 23 hours
        (None, "", OPEN),
        ("2026-06-01T15:00:00Z", "a:diaz", OPEN),  # 25 hours
        ("2026-06-02T17:00:00Z", "a:diaz", OPEN),  # after it
        ("2026-06-02T15:00:00Z", "a:reyes", OPEN),  # the writer's own
    ],
)
def test_a_reply_needs_a_message_before_it(said: str, at, writer: str, verdict: Verdict):
    text = f"{ON} Marcus Reyes {said}, {Q}."
    assert audit(_earlier(at, writer), text, time_names=BOTH)[0] is verdict


@pytest.mark.parametrize(
    ("said", "at", "hours", "verdict"),
    [
        ("between approximately 9:00 and 10:00 p.m.", "22:05", ("20:52", "22:08"), YES),
        ("from about 9:00 p.m. to 10:00 p.m.", "20:55", ("20:52", "22:08"), YES),
        ("from about 9:00 p.m. to 10:00 p.m.", "22:05", ("20:52", "22:08"), OPEN),
        ("from 9:00 p.m. to about 10:00 p.m.", "20:55", ("20:52", "22:08"), NO),
        ("from 9:00 p.m. to about 10:00 p.m.", "22:05", ("20:52", "22:08"), YES),
        ("from about 9:00 p.m. to 10:00 p.m.", "22:20", ("20:52", "22:08"), NO),
    ],
)
def test_about_is_said_of_the_end_that_says_it(said: str, at: str, hours, verdict: Verdict):
    conn = case(DAY, None)
    conn.execute("UPDATE messages SET ts_utc = ?", (f"{DAY}T{at}:00Z",))
    start, end = (f"{DAY}T{h}" for h in hours)
    text = f"{ON} {said}, Marcus Reyes told DIAZ, {Q}."
    got = audit(conn, text, time_names=BOTH, words=f"June 2, 2026, {said}", hours=(start, end))
    assert got[0] is verdict, got
    assert (MANY_RANGES in got[1]) is (verdict is OPEN)


@pytest.mark.parametrize("change", ["ts_utc = NULL", "body = 'something else'"])
def test_a_reply_says_nothing_of_messages_nobody_looked_for(change: str):
    """The event's text is stored once under an id that does not change with the claim's words, so
    it says nothing a changed claim, or a message without a time, would make untrue."""
    conn = _earlier("2026-06-02T15:00:00Z")
    conn.execute(f"UPDATE messages SET {change} WHERE id = 'm1'")
    made = _made(conn, f"{ON} Marcus Reyes replied to DIAZ, {Q}.")
    (event,) = [a for a in made if a.template_id == "event"]
    assert "reply" not in event.text and "no message" not in event.text, event.text


def test_a_reply_with_nothing_before_it_is_the_experts():
    made = _made(_earlier(None), f"{ON} Marcus Reyes replied to DIAZ, {Q}.")
    assert [is_unread_event(a.template_id, a.text) for a in made].count(True) == 1


def test_a_reply_another_wrote_is_still_contradicted():
    text = f"{ON} Marcus Reyes replied to DIAZ, {Q}."
    assert audit(case(DAY, None, writer="diaz"), text)[0] is NO


def _row(template: str = "record_time", **params) -> Assumption:
    return instantiate("c", template, {"person_ids": ("person:reyes", "person:diaz"), **params})


def _window(raw: str, start: str, end: str) -> TimeWindow:
    a, b = (datetime.fromisoformat(f"{DAY}T{x}").replace(tzinfo=UTC) for x in (start, end))
    return TimeWindow(start_utc=a, end_utc=b, tz="UTC", raw=raw)


@pytest.mark.parametrize(
    ("raw", "start", "end", "outcome"),
    [  # the message is at 16:00
        ("at about 4:08 p.m.", "16:00", "16:16", "pass"),
        ("at about 4:20 p.m.", "16:12", "16:28", "inconclusive"),
        ("at approximately 3:30 p.m.", "15:22", "15:38", "inconclusive"),
        ("at about 4:31 p.m.", "16:23", "16:39", "fail"),
        ("at 4:20 p.m.", "16:12", "16:28", "fail"),
        ("between approximately 2:00 and 3:45 p.m.", "13:52", "15:53", "inconclusive"),
        ("between 2:00 p.m. and about 3:45 p.m.", "14:00", "15:53", "inconclusive"),
        ("from about 2:00 p.m. to 3:45 p.m.", "13:52", "15:45", "fail"),  # only that end
        ("after about 4:15 p.m.", "16:15", "23:59", "inconclusive"),
        ("around noon", "11:52", "12:08", "fail"),
    ],
)
def test_a_time_that_is_about_fails_only_past_half_an_hour(raw, start, end, outcome):
    row = _row(quoted_text=QUOTE, window=_window(raw, start, end))
    r = CHECKS["time"].run(row, case(DAY, None))
    assert r.outcome.value == outcome, r.detail
    if outcome == "inconclusive":
        assert "m1" in r.record_ids
        assert "leave room for the time of m1, so it does not contradict the claim" in r.detail


def test_a_time_that_is_about_beside_an_account_two_people_use():
    """A record at the edge of the time settles nothing, also once the shared account's records
    are left out."""
    conn = case(DAY, None)
    at = "2026-07-01T00:00:00Z"
    conn.execute("INSERT INTO accounts VALUES ('a:two','s','x',NULL,'Signal','+12125557777',NULL)")
    for i, who in enumerate(("person:reyes", "person:lee")):
        conn.execute("INSERT OR IGNORE INTO persons VALUES (?,'LEE','expert:t')", (who,))
        conn.execute(
            "INSERT INTO identity_links VALUES (?,'a:two',?,'confirmed','confirmed','t',"
            "'expert:t',?)",
            (f"l:two{i}", who, at),
        )
    window = _window("between about 4:05 p.m. and 7:00 p.m.", "15:57", "19:00")
    row = _row("no_contact", window=window, device_ids=("d",))
    assert CHECKS["absence"].run(row, conn).outcome.value == "inconclusive"
    conn.execute(
        "INSERT INTO messages (id,source_id,locator,thread_id,sender_account_id,direction,ts_utc,"
        "body) VALUES ('m2','s','x','t','a:two','incoming','2026-06-02T18:00:00Z','hello')"
    )
    conn.execute("INSERT INTO message_recipients VALUES ('m2','a:diaz',NULL)")
    r = CHECKS["absence"].run(row, conn)
    assert r.outcome.value == "inconclusive", r.detail


def _near(conn: sqlite3.Connection, row: Assumption) -> list[CheckResult]:
    conn.execute("UPDATE devices SET timezone = 'UTC'")
    checks = run_checks(row, conn)
    assert [r.outcome.value for r in checks if r.check_name == "time"] == ["inconclusive"]
    return NearestRecordCheck().after([row], checks, conn)


def test_a_message_the_words_leave_room_for_is_no_near_miss():
    row = _row(quoted_text=QUOTE, window=_window("at about 4:20 p.m.", "16:12", "16:28"))
    assert _near(case(DAY, None), row) == []


def test_no_call_a_day_off_is_named_beside_one_the_words_leave_room_for():
    conn = case(LATER, DAY)  # a call at 18:00 that day
    conn.execute(
        "INSERT INTO calls (id,source_id,locator,device_id,app,from_account_id,to_account_id,"
        "direction,ts_utc,duration_s) VALUES ('c2','s','x','d','Signal','a:reyes','a:diaz',"
        "'incoming','2026-06-03T18:20:00Z',90)"
    )
    w = _window("at about 6:20 p.m.", "18:12", "18:28")
    assert _near(conn, _row(channels=("call",), window=w)) == []


@pytest.mark.parametrize(
    ("raw", "outcome"),
    [  # the message at 16:00 is one too many
        ("from about 3:50 p.m. to 6:00 p.m.", "inconclusive"),
        ("from 3:50 p.m. to about 6:00 p.m.", "fail"),  # only that end
        ("from 3:50 p.m. to 6:00 p.m.", "fail"),
    ],
)
def test_a_count_from_a_time_that_is_about(raw: str, outcome: str):
    w = _window(raw, "15:42" if "from about" in raw else "15:50", "18:00")
    row = _row("message_count", window=w, expected_count=0, count_op="eq", device_ids=("d",))
    r = CHECKS["count"].run(row, case(DAY, None))
    assert r.outcome.value == outcome, r.detail


@pytest.mark.parametrize(
    ("words", "seconds", "outcome"),
    [
        ("two minutes", 120, "pass"),
        ("two minutes", 119, "inconclusive"),
        ("two minutes", 114, "inconclusive"),
        ("two minutes", 113, "fail"),
        ("two minutes", 180, "fail"),  # the upper end stays
        ("half an hour", 1790, "inconclusive"),
        ("half an hour", 1709, "fail"),
        ("one minute and 59 seconds", 118, "fail"),  # to the second
        ("two minutes and 30 seconds", 149, "fail"),
        ("at least two minutes", 119, "fail"),
    ],
)
def test_a_round_length_a_call_falls_just_short_of(words: str, seconds: int, outcome: str):
    conn = case(LATER, DAY)
    conn.execute("UPDATE calls SET duration_s = ?", (seconds,))
    w = _window("June 2, 2026", "00:00", "23:59")
    row = _row(channels=("call",), duration_s=duration_range(words), window=w)
    r = CHECKS["time"].run(row, conn)
    assert r.outcome.value == outcome, r.detail
    if outcome == "inconclusive":
        assert f"c1 ({seconds} s) is no more than" in r.detail


@pytest.mark.parametrize(
    ("words", "seconds", "verdict"),
    [
        ("half an hour", 1859, YES),
        ("half an hour", 1860, OPEN),
        ("half an hour", 2250, OPEN),  # a quarter longer
        ("half an hour", 2251, NO),
        ("half an hour", 1709, NO),
        ("an hour", 7100, NO),
        ("two hours", 7259, YES),
        ("two hours", 8000, OPEN),
        ("an hour and a half", 5459, YES),
        ("30 minutes", 1859, YES),
        ("30 minutes", 1860, NO),  # a length in minutes stays exact at its upper end
        ("two minutes", 179, YES),
        ("two minutes", 180, NO),
        ("half a minute", 58, OPEN),
    ],
)
def test_a_length_in_hours_is_read_to_the_minute(words: str, seconds: int, verdict: Verdict):
    conn = _call(f"duration_s = {seconds}")
    text = f"{ON} the call between Marcus Reyes and DIAZ lasted {words}."
    row = {"channels": ["call"], "duration": {"as_written": words}}
    got, why = ask(conn, text, ClaimType.TIMING, "record_time", **row)
    assert got is verdict, why
    longer = LONGER.format(words, f"c1 ({seconds} s)")
    assert (longer in why) is (verdict is OPEN and seconds > 60)


@pytest.mark.parametrize(
    "said",
    [
        "had a LINE call",
        "had a Line call",
        "had a line call",
        "had a call on LINE",
        "spoke by line",
    ],
)
def test_a_line_call_is_no_ordinary_call(said: str):
    text = f"{ON} Marcus Reyes and DIAZ {said}."
    assert ask(_call(), text, ClaimType.TIMING, "record_time", channels=["call"])[0] is OPEN


@pytest.mark.parametrize("said", ["on the Phone app", "in Messages", "on Threads", "over LINE"])
def test_an_app_with_a_plain_name_is_an_app(said: str):
    text = f"{ON} Marcus Reyes told DIAZ, {Q}, {said}."
    assert audit(case(DAY, None), text, time_names=BOTH)[0] is OPEN


@pytest.mark.parametrize(
    ("said", "want"),
    [
        ("sent DIAZ a message on Chat stating", OPEN),
        ("sent DIAZ a message on chat stating", OPEN),
        ("messaged DIAZ on Chat,", OPEN),
        ("sent DIAZ a message in the chat stating", YES),
        ("sent DIAZ a message in the Signal Chat stating", YES),
    ],
)
def test_chat_may_be_the_app_of_that_name(said: str, want: Verdict):
    # Google Chat calls itself Chat; every message here is on Signal
    assert audit(case(DAY, None), f"{ON} Marcus Reyes {said} {Q}.", time_names=BOTH)[0] is want


def test_a_line_that_is_no_app_changes_nothing():
    text = f"{ON} Marcus Reyes had a call with DIAZ on his phone line."
    assert NOT_READ not in ask(_call(), text, ClaimType.TIMING, "record_time", channels=["call"])[1]


def test_words_that_open_a_quote_change_nothing():
    text = f"{ON} DIAZ sent Marcus Reyes a Signal message containing the words {Q}."
    assert audit(case(DAY, None), text, who=("DIAZ",), time_names=BOTH)[0] is NO


def _iphone(service: str, linked: bool = True) -> sqlite3.Connection:
    """An iPhone with one message each way of one service on "Native Messages", which holds both,
    and a FaceTime call. The other number is a named person's, on two apps, or nobody's."""
    other = "sms" if service == "imessage" else "imessage"
    app = "Native Messages"
    messages = (
        ("m1", HIS, MINE, f"{DAY}T16:00:00Z", QUOTE, app, service),
        ("m2", MINE, HIS, f"{DAY}T16:05:00Z", "on my way now", app, service),
        ("m3", MINE, THIRD, "2026-03-02T16:00:00Z", "see you there", app, other),
        ("m4", THIRD, MINE, "2026-03-02T17:00:00Z", "ok then", "WhatsApp", None),
    )
    calls = (("c1", HIS, MINE, f"{DAY}T18:00:00Z", 60, "FaceTime"),)
    return phone_case(messages, calls, links={HIS: (REYES,)} if linked else {})


@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize(("service", "word"), [("imessage", "iMessages"), ("sms", "SMS messages")])
def test_a_number_is_read_on_the_app_that_holds_the_service(service, word, linked):
    # v5 V096: the row searches "imessage", the number's account is on "Native Messages"
    conn, row = _iphone(service, linked), {"people": [], "phones": ["Item 1"]}
    row["accounts"] = [{"as_written": NUM, "app": "Native Messages"}]
    row["channels"] = ["Native Messages"]
    two = f"{ON} Item 1 and {NUM} exchanged {{}} {word}."
    for n in (2, 3):
        text, count = two.format(n), {"count": {"value": n}}
        got = ask(conn, text, ClaimType.COUNT, "message_count", **row, **count)
        assert NOT_READ not in got[1], got
        assert got[0] is not (NO if n == 2 else YES)
    none = f"{ON} Item 1 did not exchange any {word} with {NUM}."
    got = ask(conn, none, **row)
    assert NOT_READ not in got[1], got
    assert got[0] is (NO if service == "imessage" else OPEN)
    writes = f"{ON} {NUM} sent Item 1 an {word.split()[0].rstrip('s')} stating {Q}."
    got = ask(conn, writes, ClaimType.COMMUNICATION, "sender", None, **row, quoted_text=QUOTE)
    assert NOT_READ not in got[1], got


@pytest.mark.parametrize("how", ["by text message", "via iMessage", "in a text", "with a message"])
def test_a_reply_by_text_is_no_reply_to_a_text(how: str):
    # v5 V004: "replied to the TARGET PHONE by iMessage"
    text = f"{ON} REYES replied to the phone {how}: {Q}."
    assert not whole_claim._ANSWERS_RE.search(text)
    assert whole_claim._ANSWERS_RE.search(f"{ON} REYES replied to the last text message: {Q}.")


@pytest.mark.parametrize("day", ["December 31, 9999", "January 1, 0001", "12/31/9999"])
@pytest.mark.parametrize("when", ["On {}", "Between June 2, 2026 and {}", "At 11:59 p.m. on {}"])
def test_a_year_with_no_next_or_last_is_not_read(day: str, when: str):
    # the day after December 31, 9999 is no date: the reading crashed
    text = f"{when.format(day)}, Marcus Reyes told DIAZ, {Q}."
    for words in (day, "June 2, 2026"):
        verdict, why = audit(case(DAY, None), text, time_names=BOTH, words=words)
        assert verdict is OPEN
        assert f"the year {'0001' if '0001' in day else '9999'}; not read" in why


# -- the words one range holds --------------------------------------------------------------------


def _held(text: str, start: str, end: str, **more) -> range_words.Held:
    z = ZoneInfo("America/New_York")
    a, b = (datetime.fromisoformat(x).replace(tzinfo=z).astimezone(UTC) for x in (start, end))
    w = TimeWindow(start_utc=a, end_utc=b, tz=z.key, raw=text)
    return range_words.held(text, w, _DATE_TIMES, **more)


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("on June 2, 2026", "2026-06-02T00:00", "2026-06-03T00:00"),
        ("on Tuesday, June 2, 2026", "2026-06-02T00:00", "2026-06-02T23:59:59"),
        ("between June 2 and June 4, 2026", "2026-06-02T00:00", "2026-06-05T00:00"),
        ("in the period from June 2 to June 4, 2026", "2026-06-02T00:00", "2026-06-05T00:00"),
        ("on June 2, 2026, at 9:14 p.m.", "2026-06-02T21:14", "2026-06-02T21:15"),
        ("on the morning of June 2, 2026, at 9:14", "2026-06-02T09:14", "2026-06-02T09:15"),
        (
            "on June 2, 2026, after 9:05 p.m. and before 9:20 p.m.",
            "2026-06-02T21:05",
            "2026-06-02T21:20",
        ),
        ("in October 2026", "2026-10-01T00:00", "2026-11-01T00:00"),  # W1
        ("on Independence Day, July 4, 2026", "2026-07-04T00:00", "2026-07-05T00:00"),
    ],
)
def test_a_range_holds_the_words_that_say_it(text: str, start: str, end: str):
    got = _held(text, start, end)
    assert got.used
    assert not got.unread


@pytest.mark.parametrize(
    ("text", "start", "end"),
    [
        ("before June 2, 2026", "2026-06-02T00:00", "2026-06-03T00:00"),
        ("on June 2, 2026", "2026-06-02T00:00", "2026-06-04T00:00"),
        ("on June 2, 2026, at 9:14 p.m.", "2026-06-02T21:14", "2026-06-03T21:15"),
        ("in October 2026", "2026-10-01T00:00", "2026-10-31T00:00"),
        ("between June 2 and June 4, 2026", "2026-06-02T00:00", "2026-06-04T00:00"),
        ("on June 2 and June 4, 2026", "2026-06-02T00:00", "2026-06-05T00:00"),
    ],
)
def test_a_range_that_is_not_the_one_written_holds_no_word_of_it(text: str, start: str, end: str):
    assert not _held(text, start, end).used


def test_two_days_named_one_by_one_are_marked():
    got = _held("on June 2 and 3, 2026", "2026-06-02T00:00", "2026-06-04T00:00")
    assert got.each
    assert not _held("between June 2 and 3, 2026", "2026-06-02T00:00", "2026-06-04T00:00").each


def test_a_day_with_no_year_is_marked():
    assert _held("on June 2", "2026-06-02T00:00", "2026-06-03T00:00").no_year
    assert not _held("on June 2, 2026", "2026-06-02T00:00", "2026-06-03T00:00").no_year

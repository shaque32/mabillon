"""The time zone a document or a claim writes in its own words (finds I4 and I5 of the 2026-12-30
bug hunt; core/audit/document_zone.py). Every document and message is invented; the model is
scripted."""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo, available_timezones

import pytest

from core.audit import document_zone
from core.audit.assumption_filler import (
    LocalAssumptionFiller,
    Reject,
    stray_zones,
    zone_offset,
)
from core.audit.assumptions import TemplateAssumptionBuilder
from core.contracts import CheckOutcome
from core.timeline.stated import read_document
from tests.fake_model import FakeModel
from tests.test_about_a_day import MESSAGE, QUOTE, _checks, _message, build
from tests.test_affidavit_wording import claim, proposal
from tests.zone_sentences import (
    DATES_ALONE,
    DATES_APPROXIMATE,
    DATES_HARMLESS,
    DATES_HARMLESS_THAT_STOP,
    FRESH_NONE,
    FRESH_NONE_2,
    FRESH_ZONE,
    FRESH_ZONE_2,
    GIVES_A_ZONE,
    GIVES_NONE,
    IN_ONE_NUMBER,
    PHONE_SET_ANOTHER_LISTED,
    PHONE_SET_ELSEWHERE,
    PHONE_SET_IN_NEW_YORK,
    REFUSED_ALL_THE_SAME,
    SET_TO_NO_ZONE,
    STILL_PASSED_OVER,
    ZONES,
)
from ui.gaps_rows import _dated_claims

PASS, FAIL = CheckOutcome.PASS, CheckOutcome.FAIL
AT_9 = {"start": "2026-06-02T21:07", "end": "2026-06-02T21:08", "zone": "phone"}
CITIES = [
    ("New York", "America/New_York", -4),
    ("Chicago", "America/Chicago", -5),
    ("Denver", "America/Denver", -6),
    ("Los Angeles", "America/Los_Angeles", -7),
    ("Phoenix", "America/Phoenix", -7),  # no summer time: Denver's winter clock all year
    ("Detroit", "America/Detroit", -4),
    ("Anchorage", "America/Anchorage", -8),
    ("Honolulu", "Pacific/Honolulu", -10),
]


def _case(*sentences: str, zone: str = "America/New_York"):
    """One phone in New York and a document of these paragraphs."""
    conn = build([])
    conn.execute("UPDATE devices SET timezone = ?", (zone,))
    conn.execute(
        "INSERT INTO sources VALUES ('g1','govdoc','full_extraction','not_applicable','a','1',"
        "NULL,NULL,NULL,'2026-07-01T00:00:00Z')"
    )
    conn.execute("INSERT INTO govdocs VALUES ('g1','g1','Affidavit','affidavit')")
    for i, t in enumerate(sentences):
        conn.execute(
            "INSERT INTO govdoc_paragraphs VALUES (?,'g1',1,?,NULL,0,?,?,0)",
            (f"p{i}", i + 1, len(t), t),
        )
    return conn


def _run(conn, text: str, words: str, times=AT_9):
    """The claim (the document's first paragraph) filled, and why nothing was if it was not."""
    item = proposal(window={"as_written": words, **times}, **MESSAGE).model_dump()
    f = LocalAssumptionFiller(FakeModel(json.dumps({"assumptions": [item]})), conn,
                              template="{claim} {paragraph} {templates} {channels}")  # fmt: skip
    made = TemplateAssumptionBuilder(f).build(claim(text).model_copy(update={"paragraph_id": "p0"}))
    return made, " ".join(d.reason for d in f.drops)


def _said(lead: str) -> str:
    return f'{lead}, Marcus Reyes wrote to Owner on Viber: "{QUOTE}".'


# ---------------------------------------------------------------- the zone a document states


def _zone(*texts: str) -> str | None:
    one = document_zone.settle(s for t in texts for s in document_zone.statements(t))
    return one.zone if one is not None else None


@pytest.mark.parametrize(
    ("sentence", "zone"),
    [
        ("All times in this affidavit are in Coordinated Universal Time (UTC).", "utc"),
        ("Unless otherwise noted, all times are Eastern Time.", "eastern time"),
        ("I converted all times from UTC to Pacific Time.", "pacific time"),
        ("The time zone used in this report is Central Time.", "central time"),
        ("All times are EST.", "est"),
        ("(All times UTC.)", "utc"),
        ("Times herein: Mountain.", "mountain time"),
        ("ALL DATES/TIMES UTC", "utc"),
        ("ALL TIMES EASTERN", "eastern time"),
        # no statement of the document's times
        ("At 9:07 p.m. EST, DIAZ called REYES.", None),
        ("DIAZ called three times in Eastern Queens.", None),
        ("The New York Times reported the times of the calls.", None),
        ("DIAZ wrote that night from 14 Chicago Avenue many times.", None),
        ('REYES wrote, "all times are UTC".', None),
        # words with a slash or a capital that name no zone
        ("The dates and times of the Signal/Telegram messages are listed below.", None),
        ("The messages were recorded in Mountain View.", None),
        ("At all other times DIAZ was at home.", None),
    ],
)
def test_a_document_that_states_the_zone_of_its_times(sentence, zone):
    assert _zone(sentence) == zone


@pytest.mark.parametrize(
    "sentence",
    [
        "The report lists its timestamps in UTC.",
        "All times are in Pacific Time except those in paragraph 9.",
        "All times are in British Summer Time.",
        "All times are in UTC-5.",
        "All times are Springfield time.",
        "All times are East Chicago time.",
        "All times are in Europe/London.",
        "Dates and times are given in US/Eastern.",
        "London time is used for all times in this affidavit.",
        # one table's or list's, never the whole document's
        "The times listed below are in UTC.",
        "Times above are in UTC.",
        "The timestamps shown below are UTC.",
        "All times below are in UTC.",
        # other words for the document's times
        "All other times in this affidavit are in UTC.",
        "All time references in this affidavit are in UTC.",
        "The time listed for each message is in UTC.",
        "All calls and messages below are listed in UTC.",
    ],
)
def test_a_zone_code_does_not_read_is_never_passed_over(sentence):
    with pytest.raises(document_zone.Unread):
        _zone(sentence)


@pytest.mark.parametrize("sentence", GIVES_A_ZONE)
def test_no_sentence_that_gives_the_times_a_zone_is_passed_over(sentence):
    """The class, not a list of phrases (review of PR #419): the claim is not tested and the
    Timeline does not read its time in the phone's zone."""
    with pytest.raises(document_zone.Unread):
        _zone(sentence)
    (st,) = [
        s
        for s in read_document(_case("On June 2, 2026, at 9:07 p.m., DIAZ called.", sentence))
        if s.paragraph_id == "p0"
    ]
    about = "approximate" in sentence
    assert st.kind == "unread"
    assert st.note == (document_zone.APPROXIMATE if about else document_zone.NOT_READ)


@pytest.mark.parametrize("sentence", IN_ONE_NUMBER)
def test_every_zone_in_the_singular_is_refused(sentence):
    for z in ZONES:
        with pytest.raises(document_zone.Unread):
            print(_zone(sentence.format(z)), z)


@pytest.mark.parametrize("sentence", REFUSED_ALL_THE_SAME)
def test_what_is_not_on_the_closed_list_is_refused(sentence):
    """The cost of the rule: a claim is left untested, never judged in the wrong zone."""
    with pytest.raises(document_zone.Unread):
        _zone(sentence)


def _abbreviations() -> set[str]:
    """Every abbreviation the time zone database has used since 1970, "-05" (Bogota) too."""
    out = {"Z", "UT"}
    for name in available_timezones():
        zone = ZoneInfo(name)
        out |= {
            datetime(y, m, 15, 12, tzinfo=zone).tzname()
            for y in range(1970, 2038, 1)
            for m in (1, 7)
        }
    return out


def test_every_abbreviation_of_the_zone_database_is_read_or_refused():
    names = _abbreviations()
    assert {"SAST", "WIB", "WEST", "ChST", "NZDT", "EDT"} <= names
    assert {"-05", "+0530"} <= names
    for z in sorted(names | {"EST5EDT", "MST7MDT", "WAST", "ICT", "COT", "VET", "ART"}):
        forms = ["All times in this affidavit are in {}.", "The phone was set to {}."]
        # after other words "-05" is any number, and COT any three letters
        if z[-1:].isalpha() and z not in {"COT", "VET", "ART"}:
            forms += ["The log is in {}.", "{} is used."]
        for form in forms:
            found = document_zone.statements(form.format(z))
            assert found, form.format(z)


def test_a_zone_that_ends_the_paragraph_before_is_beside_its_time():
    """A paragraph can break after "p.m." and leave "EDT." to the next (v5's affidavit)."""
    conn = _case("On June 2, 2026, DIAZ called REYES at 3:03 p.m.", "EDT.", "REYES called back.")
    assert document_zone.of_paragraph(conn, "p0") is None
    assert document_zone.by_document(conn) == {}
    conn = _case("On June 2, 2026, at 3:03 p.m., DIAZ called REYES.", "EDT.")
    with pytest.raises(document_zone.Unread):
        document_zone.of_paragraph(conn, "p0")


@pytest.mark.parametrize(
    "whose",
    ["The examiner's phone", "My device", "The forensic tablet", "Each phone", "The laptop"],
)
def test_only_a_seized_phone_can_be_set_to_a_zone(whose):
    with pytest.raises(document_zone.Unread):
        _zone(f"{whose} was set to UTC.")
    assert _zone("DIAZ's phone was set to UTC.") is None


@pytest.mark.parametrize("sentence", GIVES_NONE + SET_TO_NO_ZONE + FRESH_NONE + FRESH_NONE_2)
def test_a_zone_or_a_time_word_alone_gives_the_document_no_zone(sentence):
    assert _zone(sentence) is None
    assert [s for s in document_zone.statements(sentence) if not s.phone_set] == []


def test_two_zones_in_one_document_are_not_read():
    with pytest.raises(document_zone.Unread):
        _zone("All times are Honolulu time.", "All times are in Denver time.")
    # two names of one clock are one zone
    assert _zone("All times are Chicago time.", "All times are in Central Time.") == "central time"


@pytest.mark.parametrize(("city", "iana", "july"), CITIES)
def test_each_city_the_closed_list_names_is_read_as_its_own_clock(city, iana, july):
    zone = _zone(f"All times in this affidavit are {city} time.")
    assert zone is not None
    assert zone_offset(zone, datetime(2026, 7, 1, 12)).total_seconds() == july * 3600
    conn = _case(_said("On June 2, 2026, at 9:07 p.m."), f"All times are {city} time.", zone=iana)
    made, why = _run(conn, _said("On June 2, 2026, at 9:07 p.m."), "On June 2, 2026, at 9:07 p.m.")
    assert [a.template_id for a in made][:1] == ["record_time"], why
    assert made[0].params.window.tz == iana
    assert document_zone.CITY_TIMES[f"{city.lower()} time"] == iana


def test_a_true_claim_from_a_document_that_keeps_utc_passes():
    """Find I5: 9:07 p.m. UTC was read as 9:07 p.m. in New York, and a true claim failed."""
    text = _said("On June 2, 2026, at 9:07 p.m.")
    conn = _case(text, "All times in this affidavit are in Coordinated Universal Time (UTC).")
    _message(conn, "msg:1", "2026-06-02T21:07:10Z")
    made, why = _run(conn, text, "On June 2, 2026, at 9:07 p.m.")
    assert [r.outcome for r in _checks(conn, made)][:1] == [PASS], why
    assert made[0].params.window.tz == "UTC"


@pytest.mark.parametrize(
    "sentence",
    [
        "Every time in this affidavit is in UTC.",
        "All times in this affidavit are in Z.",
        "All times are +00:00.",
        "TZ: UTC.",
        "Cellebrite Physical Analyzer was set to UTC.",
        "For consistency, UTC is used.",
        "All times are in America.",
        "All times are in the local time of Raleigh.",
        "The times are the server's.",
        "All dates are local to Chicago.",
        "All dates in this affidavit are the server's.",
        "The dates of the calls are the server's.",
        "The dates are in server time.",
        "These dates are in server time.",
        "The dates are according to the server.",
        "The dates below are according to the server.",
        "The dates of the calls are according to the server.",
        "The dates are based on the server's clock.",
        "The dates track the server's clock.",
    ],
)
def test_a_true_claim_is_never_contradicted_when_the_zone_is_not_read(sentence):
    """The message is at 21:07 UTC, as the document says in words code does not read. Read in the
    phone's zone, the claim would fail."""
    text = _said("On June 2, 2026, at 9:07 p.m.")
    conn = _case(text, sentence)
    _message(conn, "msg:1", "2026-06-02T21:07:10Z")
    made, why = _run(conn, text, "On June 2, 2026, at 9:07 p.m.")
    assert not made and "which code does not read" in why


def test_a_phone_the_document_says_was_set_to_another_zone():
    """The case records New York for the phone and the document says UTC: at 21:07 UTC a true
    claim failed (duet's review of 35c33a06). The Timeline and the reason say which it is."""
    text = _said("On June 2, 2026, at 9:07 p.m.")
    for said in (
        "The phone was set to UTC.",
        "The phone's time zone was UTC.",
        "The device was set to GMT.",
        "REYES's phone was set to UTC.",
        "DIAZ's phone was set to Pacific Time.",
        "The target phone was set to Eastern Standard Time.",  # an hour off in June
        "The phone was set to Zulu.",
        "The phone was set to EST/PDT.",
    ):
        conn = _case(text, said)
        _message(conn, "msg:1", "2026-06-02T21:07:10Z")
        made, why = _run(conn, text, "On June 2, 2026, at 9:07 p.m.")
        assert not made and said.rstrip(".") in why, said
        (st,) = [s for s in read_document(conn) if s.paragraph_id == "p0"]
        assert st.kind == "unread", said
    conn = _case(text, "The phone was set to UTC.")
    (st,) = [s for s in read_document(conn) if s.paragraph_id == "p0"]
    assert st.note == document_zone.PHONE_SET


@pytest.mark.parametrize("said", PHONE_SET_ELSEWHERE + PHONE_SET_ANOTHER_LISTED)
def test_no_word_a_phone_is_set_to_has_to_be_known(said):
    """The sentence's shape is enough (duet's review of e766d817): the message stands where the
    document's words put it, five hours off the phone's own clock, and a true claim is not
    contradicted."""
    text = _said("On June 2, 2026, at 9:07 p.m.")
    for dated, words in ((text, "On June 2, 2026, at 9:07 p.m."), (_said("On June 2, 2026"),) * 2):
        conn = _case(dated, said)
        _message(conn, "msg:1", "2026-06-03T04:30:00Z")
        made, why = _run(conn, dated, words.split(", Marcus")[0])
        assert not made and "the document says" in why, why
        (st,) = [s for s in read_document(conn) if s.paragraph_id == "p0"]
        assert st.kind == "unread"


@pytest.mark.parametrize("said", PHONE_SET_IN_NEW_YORK + SET_TO_NO_ZONE)
def test_a_phone_set_to_its_own_clock_or_to_no_zone_stops_no_claim(said):
    text = _said("On June 2, 2026, at 9:07 p.m.")
    conn = _case(text, said)
    _message(conn, "msg:1", "2026-06-03T01:07:10Z")
    made, why = _run(conn, text, "On June 2, 2026, at 9:07 p.m.")
    assert [r.outcome for r in _checks(conn, made)][:1] == [PASS], why


@pytest.mark.parametrize("sentence", FRESH_ZONE + FRESH_ZONE_2)
def test_no_fresh_sentence_on_a_phones_clock_is_passed_over(sentence):
    assert document_zone.statements(sentence)


@pytest.mark.parametrize("sentence", (*DATES_ALONE, *DATES_HARMLESS_THAT_STOP))
def test_a_sentence_about_the_documents_dates_alone_is_not_read(sentence):
    """ "All dates in this affidavit are the server's." was passed over, so a true claim at 21:07
    UTC was Contradicted (CodeRabbit's find on #413, the duet's review of 0c7523c0)."""
    with pytest.raises(document_zone.Unread) as e:
        document_zone.settle(document_zone.statements(sentence))
    assert e.value.note == document_zone.NOT_READ


@pytest.mark.parametrize("sentence", DATES_APPROXIMATE)
def test_dates_a_document_calls_approximate(sentence):
    with pytest.raises(document_zone.Unread) as e:
        document_zone.settle(document_zone.statements(sentence))
    assert e.value.note == document_zone.APPROXIMATE


@pytest.mark.parametrize("sentence", DATES_HARMLESS)
def test_dates_that_say_nothing_of_a_clock_stop_nothing(sentence):
    assert document_zone.statements(sentence) == []


def test_all_dates_in_a_zone_on_the_list_are_read():
    assert _zone("All dates are in UTC.") == "utc"
    assert _zone("All dates in this affidavit are in Eastern Time.") == "eastern time"


@pytest.mark.parametrize("sentence", STILL_PASSED_OVER)
def test_the_known_limits_the_change_note_names_are_still_true(sentence):
    """Not wanted, but written down: the note's Open line must not go stale."""
    assert document_zone.statements(sentence) == []


def test_a_city_a_phone_was_only_in_is_not_its_clock():
    for said in ("The phone was in Chicago.", "DIAZ's phone was found in Los Angeles."):
        assert document_zone.statements(said) == []
    (st,) = document_zone.statements("The phone was set to Chicago.")
    assert (st.phone_set, st.zone) == (True, "central time")


@pytest.mark.parametrize(
    ("said", "zone", "lead", "ts"),
    [
        ("The phone was set to Eastern Time.", "America/New_York", "", "2026-06-03T01:07:10Z"),
        ("The phone was set to EDT.", "America/New_York", "", "2026-06-03T01:07:10Z"),
        ("The phone was set to UTC.", "Etc/UTC", "", "2026-06-02T21:07:10Z"),
        # the claim writes its own zone
        ("The phone was set to UTC.", "America/New_York", " EDT", "2026-06-03T01:07:10Z"),
    ],
)
def test_a_phone_set_to_its_recorded_zone_stops_no_claim(said, zone, lead, ts):
    lead = f"On June 2, 2026, at 9:07 p.m.{lead}"
    conn = _case(_said(lead), said, zone=zone)
    _message(conn, "msg:1", ts)
    made, why = _run(conn, _said(lead), lead)
    assert [r.outcome for r in _checks(conn, made)][:1] == [PASS], why
    (st,) = [s for s in read_document(conn) if s.paragraph_id == "p0"]
    assert st.compared


def test_the_zone_of_all_the_documents_times_comes_before_a_phones():
    text = _said("On June 2, 2026, at 9:07 p.m.")
    conn = _case(text, "The phone was set to Eastern Time.", "All times are in UTC.")
    _message(conn, "msg:1", "2026-06-02T21:07:10Z")
    made, why = _run(conn, text, "On June 2, 2026, at 9:07 p.m.")
    assert [r.outcome for r in _checks(conn, made)][:1] == [PASS], why


def test_an_open_date_asks_what_the_phone_was_set_to():
    text = "Item 1 never communicated with Marcus Reyes on Viber before June 5, 2026."
    conn = _case(text, "The phone was set to UTC.")
    _message(conn, "msg:1", "2026-06-02T21:07:10Z")
    f = LocalAssumptionFiller(FakeModel("{}"), conn)
    phone = conn.execute("SELECT id FROM devices").fetchone()[0]
    with pytest.raises(Reject, match="The phone was set to UTC"):
        f._open_range(claim(text).model_copy(update={"paragraph_id": "p0"}), [phone])


def test_with_no_statement_the_claim_is_read_in_the_phones_zone():
    text = _said("On June 2, 2026, at 9:07 p.m.")
    conn = _case(text, "DIAZ called REYES several times.")
    _message(conn, "msg:1", "2026-06-03T01:07:10Z")
    made, why = _run(conn, text, "On June 2, 2026, at 9:07 p.m.")
    assert [r.outcome for r in _checks(conn, made)][:1] == [PASS], why


@pytest.mark.parametrize(
    "sentence", ["All times are in British Summer Time.", "All times are Springfield time."]
)
def test_a_dated_claim_is_not_tested_when_the_documents_zone_is_not_read(sentence):
    text = _said("On June 2, 2026, at 9:07 p.m.")
    conn = _case(text, sentence)
    _message(conn, "msg:1", "2026-06-03T01:07:10Z")
    made, why = _run(conn, text, "On June 2, 2026, at 9:07 p.m.")
    assert not made and "which code does not read" in why


@pytest.mark.parametrize("zone", ["", " EDT"])
@pytest.mark.parametrize(
    "sentence",
    [
        "All dates and times are approximate.",
        "All times are approximate and in Eastern Time.",
        "The times stated in this affidavit are estimates.",
        "All dates are approximate.",
        "The dates in this affidavit are only approximate.",
    ],
)
def test_no_time_is_tested_in_a_document_that_calls_its_times_approximate(sentence, zone):
    """ "At 9:07 p.m." is then "about 9:07 p.m.": a message at 9:12 must not contradict it, nor
    where the claim writes its own zone. The reason says so and speaks of no zone."""
    lead = f"On June 2, 2026, at 9:07 p.m.{zone}"
    conn = _case(_said(lead), "All times are in Z.", sentence)
    _message(conn, "msg:1", "2026-06-03T01:12:10Z")
    made, why = _run(conn, _said(lead), lead)
    assert not made and "the document says that its times are approximate" in why
    assert "zone" not in why and sentence.rstrip(".") in why
    (st,) = [s for s in read_document(conn) if s.paragraph_id == "p0"]
    assert st.kind == "unread" and st.note == "the document says that its times are approximate"


def test_the_timeline_reads_the_documents_zone_too():
    text = "On June 2, 2026, at 9:07 p.m., DIAZ called REYES."
    conn = _case(text, "All times in this affidavit are in Coordinated Universal Time (UTC).")
    (st,) = [s for s in read_document(conn) if s.paragraph_id == "p0"]
    assert (st.zone, st.zone_of_document) == ("UTC", True)
    conn = _case(text, "All times are Springfield time.")
    (st,) = [s for s in read_document(conn) if s.paragraph_id == "p0"]
    assert st.kind == "unread" and "in words Mabillon does not read" in st.note


@pytest.mark.parametrize(
    "after",
    [
        ', DIAZ texted REYES "back 9 p.m. pst tomorrow".',
        " and again at 9:20 p.m. UTC-5, DIAZ called.",
    ],
)
def test_the_timeline_reads_only_the_zone_right_beside_its_time(after):
    conn = _case(f"On June 2, 2026, at 9:07 p.m.{after}")
    st = next(s for s in read_document(conn) if s.start_i == 0 or "9:07" in s.text)
    assert st.kind != "unread", st.note


def test_a_zone_not_read_stops_no_claim_that_states_no_date():
    """ "Never" runs to the phone's own first and last record, which no zone moves."""
    conn = _case("Item 1 never communicated with Marcus Reyes on Viber.", "All times are in UTC-5.")
    _message(conn, "msg:1", "2026-06-02T21:07:10Z")
    f = LocalAssumptionFiller(FakeModel("{}"), conn)
    phone = conn.execute("SELECT id FROM devices").fetchone()[0]
    of = {"paragraph_id": "p0"}
    never = claim("Item 1 never communicated with Marcus Reyes on Viber.").model_copy(update=of)
    assert f._open_range(never, [phone]).raw.startswith("never")
    dated = never.model_copy(update={"text": never.text.replace(".", " before June 5, 2026.")})
    with pytest.raises(Reject):
        f._open_range(dated, [phone])


# ---------------------------------------------------------------- the zone a claim writes


@pytest.mark.parametrize(
    ("lead", "ts"),
    [
        ("On June 2, 2026, at 9:07 p.m. Eastern", "2026-06-03T01:07:10Z"),
        ("At 9:07 p.m. on June 2, 2026, Eastern", "2026-06-03T01:07:10Z"),
        ("On June 2, 2026, at 9:07 p.m. New York time", "2026-06-03T01:07:10Z"),
        ("On June 2, 2026, at 9:07 p.m. (New York time)", "2026-06-03T01:07:10Z"),
    ],
)
def test_a_zone_beside_the_claims_time_is_read(lead, ts):
    conn = _case(_said(lead))
    _message(conn, "msg:1", ts)
    made, why = _run(conn, _said(lead), lead)
    assert [r.outcome for r in _checks(conn, made)][:1] == [PASS], why


@pytest.mark.parametrize(
    "lead",
    [
        "On June 2, 2026, at 9:07 p.m. Pacific",  # find I4: it was read in the phone's zone
        "At 9:07 p.m. on June 2, 2026, Pacific",
        "On June 2, 2026, at 9:07 p.m. Chicago time",
        "At 9:07 p.m. on June 2, 2026, Chicago time",
        "On June 2, 2026, at 9:07 p.m. Springfield time",
        "On June 2, 2026, at 9:07 p.m. Zulu",
    ],
)
def test_a_claim_in_another_zone_than_the_phones_is_never_read_in_the_phones(lead):
    conn = _case(_said(lead))
    _message(conn, "msg:1", "2026-06-03T01:07:10Z")
    made, _ = _run(conn, _said(lead), lead)
    assert not any(r.outcome in (PASS, FAIL) for r in _checks(conn, made) if r.check_name == "time")


def test_words_that_only_look_like_a_city_time_give_no_zone():
    for text in (
        "DIAZ spent some Chicago time at 9:07 p.m. on June 2, 2026",
        "At 9:07 p.m. in New York City",
        "DIAZ met REYES at Denver Time Deli at 9:07 p.m.",
    ):
        assert stray_zones(text) == [], text


# ---------------------------------------------------------------- the Timeline and Gaps pages


@pytest.mark.parametrize(
    "zone",
    ["UTC", "GMT", "HST", "AKST", "AKDT", "EST", "EDT", "CST/CDT", "ET", "Eastern Standard Time"]
    + [f"{city} time" for city, _, _ in CITIES],
)
def test_every_zone_a_document_can_state_is_one_the_timeline_knows(zone):
    conn = _case("On June 2, 2026, at 9:07 p.m., DIAZ called REYES.", f"All times are in {zone}.")
    (st,) = [s for s in read_document(conn) if s.paragraph_id == "p0"]
    assert st.zone and st.zone_of_document and st.compared
    name = document_zone.statements(f"All times are in {zone}.")[0].zone
    there = st.start.replace(tzinfo=ZoneInfo(st.zone)).utcoffset()
    assert there == zone_offset(name, st.start)


@pytest.mark.parametrize("zone", ["EST/PDT", "PST or MDT"])
def test_two_letters_of_two_zones_are_read_nowhere(zone):
    conn = _case("On June 2, 2026, at 9:07 p.m., DIAZ called REYES.", f"All times are in {zone}.")
    (st,) = [s for s in read_document(conn) if s.paragraph_id == "p0"]
    assert st.kind == "unread" and "in words Mabillon does not read" in st.note


def test_a_claim_on_the_gaps_page_is_dated_in_the_documents_zone():
    """The Gaps page names the claims about a quiet stretch by the claim's own dates."""
    text = "On June 2, 2026, at 9:07 p.m., DIAZ called REYES."
    conn = _case(text, "All times in this affidavit are in Coordinated Universal Time (UTC).")
    conn.execute(
        "INSERT INTO claims (id, paragraph_id, text, claim_type, status)"
        " VALUES ('C1', 'p0', ?, 'communication', 'accepted')",
        (text,),
    )
    ((_, _, (st,)),) = _dated_claims(conn)
    assert st.zone == "UTC"


@pytest.mark.parametrize(
    ("words", "hours"),
    [
        ("HST", -10),  # find: read in the phone's zone, though it is a zone code knows
        ("AKDT", -8),
        ("Eastern Standard Time", -5),  # the clock it names, in summer too, as a claim is read
        ("Eastern Daylight Time", -4),
        ("(Pacific Standard)", -8),
        ("Eastern", -4),
        ("Phoenix time", -7),
    ],
)
def test_the_timeline_reads_the_zone_beside_a_time_as_a_claim_is_read(words, hours):
    conn = _case(f"On June 2, 2026, at 9:07 p.m. {words}, DIAZ called REYES.")
    (st,) = read_document(conn)
    assert st.zone and not st.zone_of_document
    at = st.start.replace(tzinfo=ZoneInfo(st.zone)).utcoffset()
    assert at.total_seconds() == hours * 3600

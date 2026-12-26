"""What a part may say beyond the records it cites (core/audit/claim_reach.py): a first, an only, a
never or an "all" stands on a search that would have found the others, over a period the claim
names itself. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from tests.test_claim_search_checks import CHOSEN, FULL, NOOR, NOW, OTTO, VERA, Phone, part, used

LAMP = "bring the lamp to the shed"
WEEK = {"after": "2026-03-02", "before": "2026-03-06"}
QUIET = {"after": "2026-03-13", "before": "2026-03-19"}
IN = " between March 2 and March 6, 2026"
OFF = " between March 13 and March 19, 2026"


class World:
    """QUILL's phone: calls and texts with two people in one week, and a few on either side."""

    def __init__(self, fidelity: str = FULL) -> None:
        p = self.phone = Phone(fidelity)
        p.person("noor", "Noor Adeyemi")
        p.person("otto", "Otto Lind")
        for app in ("SMS", "Phone", "Line"):
            p.account(NOOR, app, tie="noor")
            p.account(OTTO, app, tie="otto")
        self.ids = {
            "before": p.call("02-20 09:00", 30, way="incoming"),
            "call": p.call("03-04 10:00", 60, way="incoming"),
            "text": p.message("03-04 10:05", LAMP),
            "reply": p.message("03-04 10:07", "ok will do", out=True),
            "to otto": p.call("03-04 11:00", 300, way="outgoing", far=OTTO),
            "noon": p.call("03-06 12:00", 45, way="incoming"),
            "missed": p.call("03-06 18:00", 0, way="missed"),
            "back": p.call("03-12 08:00", 20, way="outgoing"),
            "april": p.call("04-02 08:00", 15, way="incoming", far=OTTO),
            "late": p.message("03-20 08:00", "a new lamp came"),
        }

    def check(self, claim: str, cited: str = "", *searches: tuple[str, dict], **kw: str) -> str:
        """Refusals of an answer that calls the whole claim shown (or what `finding` says)."""
        p = self.phone
        ids = [self.ids[k.strip()] for k in cited.split(",") if k]
        quotes = [
            p.conn.execute("SELECT body FROM messages WHERE id = ?", (i,)).fetchone() for i in ids
        ]
        cites = [(i, q[0] if q else "") for i, q in zip(ids, quotes, strict=True)]
        finding = kw.pop("finding", "shown")
        looked = [used(p, what, **f) for what, f in searches]
        return p.refused(claim, part(claim, finding, *cites, searches=looked, **kw))


def calls(**f: str) -> tuple[str, dict]:
    return "calls", {"app": "Phone", **WEEK, **f}


def texts(**f: str) -> tuple[str, dict]:
    return "messages", {"app": "SMS", **WEEK, **f}


FROM_HER = {"with": "ADEYEMI"}
REACH = "speaks for more than the records it cites"


# ---------------------------------------------------------------- a search must be able to carry it


@pytest.mark.parametrize(
    ("claim", "cited", "searches"),
    [
        # every one it finds is cited, or fits
        (f"The only calls ADEYEMI made to QUILL{IN} were on March 4 and March 6.",
         "call,noon,missed", [calls(**FROM_HER)]),
        (f"QUILL's only outgoing call{IN} was to LIND.", "to otto", [calls(direction="outgoing")]),
        # the cited one is at that end
        (f"The first call from ADEYEMI{IN} came on March 4.", "call", [calls(**FROM_HER)]),
        (f"The last call on QUILL's phone{IN} was from ADEYEMI.", "missed", [calls()]),
        (f"The longest call on QUILL's phone{IN} was with LIND.", "to otto", [calls()]),
        # nothing found, over all the denial covers
        (f"ADEYEMI did not text QUILL{OFF}.", "", [texts(**FROM_HER, **QUIET)]),
        (f"ADEYEMI and QUILL had no contact{OFF}.", "",
         [("messages", {**FROM_HER, **QUIET}), ("calls", {**FROM_HER, **QUIET})]),
        (f"No text from ADEYEMI reached QUILL{OFF}.", "", [texts(**FROM_HER, **QUIET)]),
        (f"There were no calls at all{OFF}.", "", [calls(**QUIET)]),
    ],
)  # fmt: skip
def test_a_full_search_of_the_claims_own_period_carries_it(claim: str, cited: str, searches: list):
    got = World().check(claim, cited, *searches)
    # an app the files do not hold could hold others: "contact" is by any app
    assert got == "" or ("no contact" in claim and "no app was named" in got)


@pytest.mark.parametrize(
    ("claim", "cited", "searches", "why"),
    [
        # the search found more than it cites
        (f"The only call from ADEYEMI{IN} came on March 4.", "call", [calls(**FROM_HER)],
         "also finds"),
        (f"The first call from ADEYEMI{IN} came on March 6.", "noon", [calls(**FROM_HER)],
         "also holds earlier ones"),
        # a filter hides the ones that break it
        (f"The only call on QUILL's phone{IN} was with LIND.", "to otto",
         [calls(**{"with": "LIND"})], "also finds"),
        (f"Every call on QUILL's phone{IN} was incoming.", "call,noon,missed",
         [calls(direction="incoming")], REACH),
        (f"QUILL sent no texts{IN}.", "", [texts(text="ladder")], REACH),
        # calls alone do not carry "contact", nor one way a denial of both
        (f"ADEYEMI and QUILL had no contact{OFF}.", "", [calls(**FROM_HER, **QUIET)],
         "needs a search of the messages too"),
        # no period, and one that belongs to something else
        ("ADEYEMI never wrote to QUILL about a ladder.", "", [texts(text="ladder")], REACH),
        ("QUILL called LIND on March 4, 2026. LIND never called QUILL.", "",
         [calls(**{"with": "LIND", "direction": "incoming"})], REACH),
        ("On March 4, 2026, QUILL received his first call from ADEYEMI.", "call",
         [calls(after="2026-03-04", before="2026-03-04")], REACH),
    ],
)  # fmt: skip
def test_what_a_search_cannot_carry_is_open(claim: str, cited: str, searches: list, why: str):
    assert why in World().check(claim, cited, *searches)


def test_a_chosen_report_carries_no_first_and_no_none():
    report = World(CHOSEN)
    claim = f"The first call from ADEYEMI{IN} came on March 4."
    assert "not a full extraction" in report.check(claim, "call", calls(**FROM_HER))
    assert report.check(f"There were no calls{OFF}.", "", calls(**QUIET))


def test_a_second_phone_of_the_same_person_counts():
    w = World()
    c = w.phone.conn
    c.execute(
        "INSERT INTO devices (id, source_id, locator, label, timezone)"
        " VALUES ('dev:p2', 'p1', 'd2', 'Tablet', 'America/New_York')"
    )
    c.execute(
        "INSERT INTO stipulations VALUES ('stip:p2', 'device_owner', 'dev:p2', 'person:vera', 's',"
        " 'confirmed', 'expert:T', ?)",
        (NOW,),
    )
    c.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id, to_account_id,"
        " direction, ts_utc, duration_s) VALUES ('call:p1:x', 'p1', 'x', 'dev:p2', 'Phone', ?, ?,"
        " 'incoming', '2026-03-16T15:00:00Z', 60)",
        (f"acc:Phone:{NOOR}", f"acc:Phone:{VERA}"),
    )
    claim = f"ADEYEMI did not call QUILL{OFF}."
    assert REACH in w.check(claim, "", calls(phone="Phone", **FROM_HER, **QUIET))


# ---------------------------------------------------------------- a word that is no reach


@pytest.mark.parametrize(
    ("claim", "cited"),
    [
        ("The call on March 4, 2026 lasted only one minute.", "call"),
        ("QUILL did not answer ADEYEMI's call at 6:00 p.m. on March 6, 2026.", "missed"),
        ("ADEYEMI's message made no mention of a price.", "text"),
        ('The entire message read "bring the lamp to the shed".', "text"),
        ("QUILL began a call to LIND at 11:00 a.m. on March 4, 2026, which ended at 11:05 a.m.",
         "to otto"),
        ("ADEYEMI told QUILL on March 20, 2026 that a new lamp had come.", "late"),
        ("QUILL's call to LIND on March 4, 2026 was longer than ADEYEMI's call an hour before.",
         "call,to otto"),
        ("ADEYEMI first called and then texted QUILL on March 4, 2026.", "call,text"),
        ("Five minutes after that call ended, ADEYEMI texted QUILL about a lamp.", "call,text"),
        ("ADEYEMI called QUILL twice on March 6, 2026, the first at noon and the last at 6:00 p.m.",
         "noon,missed"),
    ],
)  # fmt: skip
def test_what_the_cited_records_hold_themselves_passes(claim: str, cited: str):
    assert World().check(claim, cited) == ""


@pytest.mark.parametrize(
    ("claim", "cited"),
    [
        ("ADEYEMI called QUILL at 10:00 a.m. on March 4, 2026, the first of many calls.", "call"),
        ("ADEYEMI called QUILL twice on March 6, 2026; the last was the end of their contact.",
         "noon,missed"),
        ("With a call on March 4, 2026, ADEYEMI opened the exchange with QUILL.", "call"),
        ("ADEYEMI's calls to QUILL dried up after March 12, 2026.", "call,noon,missed"),
        ("The calls between ADEYEMI and QUILL were all incoming.", "call,noon,missed"),
        ("QUILL answered each of ADEYEMI's texts.", "text,reply,late"),
        ("The only one-minute call ADEYEMI placed to QUILL was on March 4, 2026.", "call"),
        ("ADEYEMI, a new contact, called QUILL on March 4, 2026.", "call"),
        ("ADEYEMI called QUILL more often than LIND did.", "call,noon,missed"),
        ("QUILL never replied to ADEYEMI's text of March 20, 2026.", "late"),
        ("After March 6, 2026, ADEYEMI stopped calling QUILL.", "missed"),
    ],
)  # fmt: skip
def test_what_no_record_holds_is_open(claim: str, cited: str):
    assert World().check(claim, cited)


def test_a_reason_reaches_no_further_than_the_part():
    w, claim = World(), "ADEYEMI called QUILL at 10:00 a.m. on March 4, 2026."
    assert w.check(claim, "call", why="An incoming call of one minute.") == ""
    assert REACH in w.check(claim, "call", why="No earlier call from her is in the files.")


# ---------------------------------------------------------------- what breaks a "never"


@pytest.mark.parametrize(
    ("claim", "cited", "breaks"),
    [
        (f"QUILL never called LIND{IN}.", "to otto", True),
        (f"LIND never called QUILL{IN}.", "to otto", False),  # that call went the other way
        (f"ADEYEMI never texted QUILL{IN}.", "call", False),  # a call is no text
        (f"ADEYEMI never called QUILL{IN}.", "before", False),  # outside the period
        (f"Every call QUILL received{IN} was from ADEYEMI.", "to otto", False),
        (f"Every call on QUILL's phone{IN} was from ADEYEMI.", "to otto", True),
        (f"The first call from ADEYEMI{IN} was on March 6.", "call", True),
        (f"The first call from ADEYEMI{IN} was on March 4.", "noon", False),
    ],
)
def test_only_one_of_the_things_denied_breaks_a_never(claim: str, cited: str, breaks: bool):
    got = World().check(claim, cited, calls(), finding="differs", why="The record says otherwise.")
    assert (got == "") is breaks


# ---------------------------------------------------------------- days and times


@pytest.mark.parametrize(
    ("claim", "cited", "why"),
    [
        ("ADEYEMI called QUILL before March 4, 2026.", "call", "before March 4"),
        ("ADEYEMI called QUILL before March 5, 2026.", "call", ""),
        ("ADEYEMI called QUILL on March 4, 2026, after 11:00 a.m.", "call", "after 11:00"),
    ],
)
def test_a_bound_is_held_against_the_record_on_its_own_side(claim: str, cited: str, why: str):
    got = World().check(claim, cited)
    assert why in got if why else got == ""


# ---------------------------------------------------------------- what a message says is no reach


@pytest.mark.parametrize(
    "said",
    [
        "ADEYEMI wrote that nobody had called about the lamp.",
        "ADEYEMI asked for the lamp with no charge for the shed.",
        "ADEYEMI wrote that only two lamps were left in the whole shed.",
        "ADEYEMI told QUILL that the first shift begins at six and the last ends at ten.",
        "ADEYEMI asked QUILL whether all the calls had been logged.",
        "ADEYEMI wrote that daily rates begin at $40.",
        "ADEYEMI wrote that she had never got the message.",
        "The last line of the message names a shed.",
        "ADEYEMI's text had no greeting and gave no new date.",
        "Neither message has a picture.",
    ],
)
def test_a_word_in_what_a_message_says_is_left_to_the_check_of_its_words(said: str):
    got = World().check(said, "text")
    assert REACH not in got and "no file can show" not in got


@pytest.mark.parametrize(
    "said",
    [
        'ADEYEMI wrote "bring the lamp to the shed", and QUILL never answered.',
        "ADEYEMI asked for the lamp; QUILL did not respond.",
        "ADEYEMI asked for the lamp, but QUILL never wrote back.",
        "Records show that ADEYEMI never called QUILL again.",
        "ADEYEMI regularly texted QUILL.",
        "ADEYEMI texted QUILL daily.",
        "ADEYEMI texted only QUILL.",
        "ADEYEMI made no further attempt to contact QUILL.",
        "The only other person ADEYEMI texted was QUILL.",
        "Not one of ADEYEMI's texts was answered.",
        "Every one of ADEYEMI's texts was about a lamp.",
        "ADEYEMI and QUILL communicated exclusively by text.",
    ],
)
def test_the_same_words_of_the_records_themselves_need_a_search(said: str):
    got = World().check(said, "text")
    assert REACH in got or "no file can show" in got


def test_the_first_of_two_calls_told_of_is_the_earlier_one():
    w = World()
    said = "ADEYEMI called QUILL twice on March 6, 2026, the first {} and the second {}."
    p, noon, missed = w.phone, w.ids["noon"], w.ids["missed"]
    for a, b, right in ((noon, missed, True), (missed, noon, False)):
        claim = said.format("at one hour", "at another")
        at, then = claim.index(", the first"), claim.index(" and the second")
        got = p.refused(
            claim,
            part(claim[:at], "shown", noon, missed),
            part(claim[at:then], "shown", a),
            part(claim[then:], "shown", b),
        )
        assert ("is not the first" not in got) is right, got


def test_a_count_in_what_a_message_says_and_a_part_of_a_figure_count_no_records():
    w = World()
    claim = "ADEYEMI wrote QUILL that {} on March 4, 2026."
    for said in ("she had three calls to make", "the total came to 5,870 net"):
        assert "the claim counts" not in w.check(claim.format(said), "text")
    assert "the claim counts" in w.check("ADEYEMI sent QUILL seven texts.", "text")


# ---------------------------------------------------------------- words that reach nowhere


@pytest.mark.parametrize(
    ("claim", "cited", "searches"),
    [
        # a number of calls, or a file they are logged in, is no "all"
        ("Three calls from ADEYEMI to QUILL were logged between March 4 and March 6, 2026.",
         "call,noon,missed", [calls(**FROM_HER)]),
        ("Three calls from ADEYEMI to QUILL are recorded for March 4 to March 6, 2026, missed ones"
         " included.", "call,noon,missed", [calls(**FROM_HER)]),
        ("Calls from ADEYEMI to QUILL were placed on March 4 and March 6, 2026.", "call,noon", []),
        # a message or a call that only describes another thing
        ("QUILL answered ADEYEMI on March 4, 2026, without message content of any other kind.",
         "reply", []),
        # none of those just counted, and cited
        ("ADEYEMI called QUILL twice, on March 4 and at noon on March 6, 2026, and neither call"
         " lasted more than a minute.", "call,noon", []),
    ],
)  # fmt: skip
def test_what_speaks_only_of_the_records_at_hand_needs_no_more(
    claim: str, cited: str, searches: list
):
    assert World().check(claim, cited, *searches) == ""


def test_a_new_contact_is_new_beside_all_that_came_before():
    w = World()
    assert REACH in w.check("ADEYEMI, a new contact, called QUILL on March 4, 2026.", "call")
    assert w.check("ADEYEMI wrote QUILL that a new lamp came.", "late") == ""


# ---------------------------------------------------------------- beginning, end, one, every, rank

HER_WEEK = calls(**FROM_HER)
ON_THE_FOURTH = ("calls", {"app": "Phone", "with": NOOR, "after": "2026-03-04",
                           "before": "2026-03-04"})  # fmt: skip


@pytest.mark.parametrize(
    ("claim", "cited"),
    [
        # the beginning of all contact
        ("Contact between ADEYEMI and QUILL dates back to March 4, 2026.", "call"),
        ("The call activity between ADEYEMI and QUILL began on March 4, 2026.", "call"),
        ("On March 4, 2026, ADEYEMI opened a line of contact with QUILL.", "call"),
        ("ADEYEMI introduced herself to QUILL by phone on March 4, 2026.", "call"),
        ("The call of March 4, 2026 marks the outset of ADEYEMI's contact with QUILL.", "call"),
        ("ADEYEMI called QUILL on several occasions, the first on March 4, 2026.", "call"),
        ("Of ADEYEMI's calls to QUILL, the first came on March 4, 2026.", "call"),
        ("The FBI has advised that ADEYEMI began calling QUILL on March 4, 2026.", "call"),
        ("It should be noted that ADEYEMI ceased contact with QUILL after March 4, 2026.", "call"),
        # its end
        ("ADEYEMI went dark after March 4, 2026.", "text"),
        ("ADEYEMI's text of March 4, 2026 was followed by silence.", "text"),
        ("QUILL left the message unanswered.", "text"),
        ("QUILL received calls from ADEYEMI until March 4, 2026.", "call"),
        ("ADEYEMI placed one call to QUILL on March 4, 2026 and none thereafter.", "call"),
        # the one there is
        ("The one call ADEYEMI made to QUILL was on March 4, 2026.", "call"),
        ("The log shows a single call from ADEYEMI to QUILL.", "call"),
        ("To date, ADEYEMI has called QUILL one time.", "call"),
        ("ADEYEMI's contact with QUILL was limited to a call on March 4, 2026.", "call"),
        ("Contact between ADEYEMI and QUILL consisted of one call.", "call"),
        ("QUILL's log holds two calls from ADEYEMI in total, on March 6, 2026.", "noon,missed"),
        ("ADEYEMI's contact with QUILL was by telephone alone.", "call"),
        ("ADEYEMI called none but QUILL.", "call"),
        ("Nobody but ADEYEMI called QUILL.", "call,noon"),
        # every one
        ("In every case ADEYEMI called QUILL, not the other way round.", "call,noon"),
        ("Without exception, ADEYEMI placed the calls to QUILL.", "call,noon"),
        ("Whenever ADEYEMI called QUILL, it was about a lamp.", "call"),
        ("The calls went in one direction, from ADEYEMI to QUILL.", "call,noon"),
        ("ADEYEMI made the calls to QUILL; QUILL made none to her.", "call,noon"),
        # rank and habit
        ("ADEYEMI was QUILL's top contact.", "call,noon"),
        ("QUILL's busiest day for calls was March 4, 2026.", "call,to otto"),
        ("QUILL received the largest number of calls from ADEYEMI.", "call"),
        ("QUILL spent more time on calls with LIND than with anyone else.", "to otto"),
        ("ADEYEMI had a habit of calling QUILL in the morning.", "call"),
        ("As was her custom, ADEYEMI called QUILL at 10:00 a.m. on March 4, 2026.", "call"),
    ],
)
def test_the_whole_of_a_contact_rests_on_no_single_record(claim: str, cited: str):
    refused = World().check(claim, cited)
    assert REACH in refused or "no file can show" in refused


@pytest.mark.parametrize(
    ("claim", "cited", "searches"),
    [
        # carried by a search of the day or the period that the words name
        ("ADEYEMI placed a single call to QUILL on March 4, 2026.", "call", [ON_THE_FOURTH]),
        ("On March 4, 2026, the log shows a single call from ADEYEMI to QUILL.", "call",
         [ON_THE_FOURTH]),
        ("On March 4, 2026, QUILL's phone contact with ADEYEMI was limited to one call.", "call",
         [ON_THE_FOURTH]),
        ("ADEYEMI and QUILL had two calls in total on March 6, 2026.", "noon,missed",
         [calls(**{"with": NOOR, "after": "2026-03-06", "before": "2026-03-06"})]),
        # of those the claim has just counted, all of them cited
        ("ADEYEMI called QUILL three times between March 2 and March 6, 2026. In every case the"
         " call was incoming.", "call,noon,missed", [HER_WEEK]),
        ("ADEYEMI called QUILL three times between March 2 and March 6, 2026. The calls went in one"
         " direction, from ADEYEMI to QUILL.", "call,noon,missed", [HER_WEEK]),
        ("ADEYEMI called QUILL several times between March 2 and March 6, 2026, the first on"
         " March 4 and the last on March 6.", "call,noon,missed", [HER_WEEK]),
        # no word of all there is
        ("QUILL answered in a single message, \"ok will do\".", "reply", []),
        ("ADEYEMI told QUILL to bring the lamp whenever he came to the shed.", "text", []),
        ("The one-minute call came from ADEYEMI at 10:00 a.m. on March 4, 2026.", "call", []),
        ("ADEYEMI introduced herself in the text as someone looking for a lamp.", "text", []),
        ("ADEYEMI's correspondence with QUILL dated March 4, 2026 mentions a lamp.", "text", []),
        ("The start of the message reads \"bring the lamp\".", "text", []),
        ("QUILL left ADEYEMI's call of 6:00 p.m. on March 6, 2026 unanswered.", "missed", []),
        ("The analyst reported that ADEYEMI called QUILL on March 4, 2026.", "call", []),
    ],
)  # fmt: skip
def test_the_same_words_stand_with_their_search_or_where_they_say_less(
    claim: str, cited: str, searches: list
):
    assert World().check(claim, cited, *searches) == ""


def test_a_single_call_of_a_day_with_two_is_refused():
    day = {"after": "2026-03-06", "before": "2026-03-06"}
    w = World()
    claim = "ADEYEMI placed a single call to QUILL on March 6, 2026."
    assert REACH in w.check(claim, "noon", calls(**{"with": NOOR, **day}))
    # a day told after the call is the call's own, not the day that was looked over
    claim = "The log shows a single call from ADEYEMI to QUILL, on March 4, 2026."
    assert REACH in w.check(claim, "call", ON_THE_FOURTH)

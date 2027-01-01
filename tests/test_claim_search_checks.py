"""What the claim search refuses, check by check (core/audit/claim_answer.py), and what its
searches point out (core/audit/record_search.py). Every check has an answer it refuses and the
nearest one it lets through, on a small case made up here: Vera Quill's phone and the people she
writes to. Nothing here comes from a real case or from a set of claims the search was tuned on.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from core.audit import claim_search as cs
from core.audit.claim_answer import AnswerCheck, ClaimAnswer
from core.audit.record_search import RecordSearch
from core.db import apply_schema, connect
from core.review.actions import name_account

NOW = "2026-05-01T12:00:00Z"
HOME = "America/New_York"
VERA, NOOR, OTTO = "+16465550111", "+16465550122", "+16465550133"
FULL, CHOSEN = "full_extraction", "curated_report"


class Phone:
    """One phone's file, written row by row. Times are the phone's local time in 2026."""

    def __init__(self, fidelity: str = FULL, zone: str | None = HOME) -> None:
        self.conn = c = connect(":memory:")
        apply_schema(c)
        self.zone, self.n = zone, 0
        c.execute(
            "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
            " imported_at_utc) VALUES ('p1', 'axiom', ?, 'logical', 'p1.xlsx', 'x', ?)",
            (fidelity, NOW),
        )
        c.execute(
            "INSERT INTO devices (id, source_id, locator, label, timezone)"
            " VALUES ('dev:p1', 'p1', 'd', 'Phone', ?)",
            (zone,),
        )
        self.person("vera", "Vera Quill")
        c.execute(
            "INSERT INTO stipulations VALUES ('stip:1', 'device_owner', 'dev:p1', 'person:vera',"
            " 's', 'confirmed', 'expert:T', ?)",
            (NOW,),
        )
        self.account(VERA, own=True)
        # a name in a claim shows who a side was only where an expert tied the account to them: the
        # name a phone saves for a number is not enough
        self.person("noor", "Noor")
        self.account(NOOR, "Phone", tie="noor")
        self.account(NOOR, tie="noor")
        c.execute(
            "INSERT INTO contacts VALUES ('contact:p1:0', 'p1', 'k0', 'dev:p1', 'Noor', ?)", (NOOR,)
        )

    def person(self, pid: str, name: str) -> None:
        self.conn.execute(
            "INSERT INTO persons VALUES (?, ?, 'expert:T')"
            " ON CONFLICT (id) DO UPDATE SET name = excluded.name",
            (f"person:{pid}", name),
        )

    def account(self, ident: str, app: str = "SMS", own: bool = False, tie: str = "") -> str:
        aid = f"acc:{app}:{ident}"
        self.conn.execute(
            "INSERT OR IGNORE INTO accounts (id, source_id, locator, device_id, app, identifier)"
            " VALUES (?, 'p1', ?, ?, ?, ?)",
            (aid, aid, "dev:p1" if own else None, app, ident),
        )
        if tie:
            self.conn.execute(
                "INSERT OR REPLACE INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed',"
                " 'b', 'expert:T', ?)",
                (f"link:{aid}", aid, f"person:{tie}", NOW),
            )
        return aid

    def _utc(self, when: str) -> str:
        t = datetime.strptime(f"2026-{when}", "%Y-%m-%d %H:%M:%S" if when.count(":") == 2 else
                              "%Y-%m-%d %H:%M")  # fmt: skip
        t = t.replace(tzinfo=ZoneInfo(self.zone or "UTC")).astimezone(UTC)
        return t.strftime("%Y-%m-%dT%H:%M:%SZ")

    def message(self, when: str, text: str, *, out: bool = False, app: str = "SMS",
                far: str = NOOR, me: str = VERA) -> str:  # fmt: skip
        self.n += 1
        mine, theirs = self.account(me, app, own=True), self.account(far, app)
        thread, mid = f"th:{app}:{far}", f"msg:p1:{self.n}"
        self.conn.execute(
            "INSERT OR IGNORE INTO threads VALUES (?, 'p1', ?, 'dev:p1', ?, NULL)",
            (thread, thread, app),
        )
        self.conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
            " direction, ts_utc, body) VALUES (?, 'p1', ?, ?, ?, ?, ?, ?)",
            (mid, str(self.n), thread, mine if out else theirs, "outgoing" if out else "incoming",
             self._utc(when), text),
        )  # fmt: skip
        self.conn.execute(
            "INSERT INTO message_recipients VALUES (?, ?, NULL)", (mid, theirs if out else mine)
        )
        return mid

    def call(self, when: str, seconds: int | None = 60, *, way: str = "outgoing",
             app: str = "Phone", far: str | None = NOOR) -> str:  # fmt: skip
        self.n += 1
        mine = self.account(VERA, app, own=True)
        theirs = self.account(far, app) if far else None
        cid = f"call:p1:{self.n}"
        a, b = (mine, theirs) if way == "outgoing" else (theirs, mine)
        self.conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s)"
            " VALUES (?, 'p1', ?, 'dev:p1', ?, ?, ?, ?, ?, ?)",
            (cid, str(self.n), app, a, b, way, self._utc(when), seconds),
        )
        return cid

    def refused(self, claim: str, *parts: dict) -> str:
        """Why code refuses this answer; "" when every check passed."""
        answer = ClaimAnswer.model_validate({"parts": list(parts)})
        return " / ".join(AnswerCheck(self.conn).problems(claim, answer))


def part(words: str, finding: str, *records: str | tuple[str, str], **kw: object) -> dict:
    cited = [r if isinstance(r, tuple) else (r, "") for r in records]
    return {
        "words": words,
        "finding": finding,
        "records": [{"id": i, "quote": t} for i, t in cited],
        "why": "See the record.",
        **kw,
    }


def used(p: Phone, search: str, **filters: str) -> dict:
    return {
        "search": search,
        "filters": filters,
        "found": RecordSearch(p.conn).run(search, filters).total,
    }


# ---------------------------------------------------------------- what a word meant


def test_what_a_quoted_word_referred_to_is_open_until_the_chat_says_it():
    p = Phone()
    a = p.message("03-04 10:00", "is the lamp ready?")
    b = p.message("03-04 10:01", "ya the lamp is ready", out=True)
    both = [(a, "is the lamp ready?"), (b, "ya the lamp is ready")]
    claim = 'In that chat "the lamp" referred to a boat.'
    for finding in ("shown", "differs"):
        assert "that part is open" in p.refused(claim, part(claim, finding, *both))
    assert p.refused(claim, part(claim, "open", *both)) == ""
    # no quoted word is given a meaning: a plain report
    claim = "QUILL referred to a lamp."
    assert p.refused(claim, part(claim, "shown", *both)) == ""


def test_what_a_word_meant_is_shown_only_with_both_sides_of_the_chat():
    p = Phone()
    a = p.message("03-04 10:00", "which lamp, the brass one?")
    b = p.message("03-04 10:01", "ya the brass one", out=True)
    c = p.message("03-04 10:02", "ok the brass one it is")
    claim = '"The lamp" meant the brass one.'
    ask, tell, more = (a, "the brass one"), (b, "ya the brass one"), (c, "the brass one")
    for cited in ([ask], [tell], [ask, more]):  # one message, or two of one side
        assert "both cited" in p.refused(claim, part(claim, "shown", *cited))
    assert "that part is open" in p.refused(claim, part(claim, "differs", ask, tell))
    # right, and held back since "brass" stands in no list of words that name nobody
    assert "no expert tied it" in p.refused(claim, part(claim, "shown", ask, tell))


def test_a_call_log_never_shows_that_two_people_spoke():
    p = Phone()
    c = p.call("03-04 10:00", 300)
    said = "that part is open"
    assert said in p.refused("QUILL spoke with NOOR.", part("QUILL spoke with NOOR.", "shown", c))
    assert p.refused("QUILL spoke with NOOR.", part("QUILL spoke with NOOR.", "open", c)) == ""
    assert p.refused("QUILL called NOOR.", part("QUILL called NOOR.", "shown", c)) == ""
    # "talked" of a message is what the message is
    m = p.message("03-04 11:00", "hello there", out=True)
    claim = "They talked by text."
    assert p.refused(claim, part(claim, "shown", (m, "hello there"))) == ""


# ---------------------------------------------------------------- a none


def _march(p: Phone) -> None:
    for day in ("01", "20"):
        p.message(f"03-{day} 12:00", "hi")


def _none(p: Phone, claim: str, **days: str) -> str:
    s = used(p, "messages", **{"with": NOOR, "app": "SMS", **days})
    return p.refused(claim, part(claim, "shown", searches=[s]))


def test_a_none_is_shown_only_over_a_period_the_claim_names_end_to_end():
    p = Phone()
    _march(p)
    days = {"after": "2026-03-05", "before": "2026-03-10"}
    for claim in (
        "There were no messages after March 5, 2026.",
        "There were never any messages.",
        "There were no messages on March 7, 2026.",
        "There were no messages between March 5 and March 14, 2026.",
    ):
        assert "the claim names no period" in _none(p, claim, **days), claim
    assert _none(p, "There were no messages between March 5 and March 10, 2026.", **days) == ""
    # a month is a period with both its ends
    p = Phone()
    p.message("02-01 12:00", "hi")
    p.message("04-20 12:00", "hi")
    month = {"after": "2026-03-01", "before": "2026-03-31"}
    assert _none(p, "There were no messages in March 2026.", **month) == ""


def test_a_none_over_files_that_end_inside_the_period_is_refused():
    p = Phone()
    p.message("03-01 12:00", "hi")
    claim = "There were no messages between March 5 and March 10, 2026."
    days = {"after": "2026-03-05", "before": "2026-03-10"}
    assert "from after the period" in _none(p, claim, **days)
    p = Phone(CHOSEN)
    _march(p)
    assert "not a full extraction" in _none(p, claim, **days)


# ---------------------------------------------------------------- who wrote

ORDER = "need the frames by noon"


def _borrowed(text: str, me: str = VERA, app: str = "SMS") -> tuple[Phone, str]:
    p = Phone()
    p.message("03-06 09:00", text, out=True, me=me, app=app)  # a Friday
    return p, p.message("03-07 09:00", ORDER, out=True, me=me, app=app)


def test_a_record_sent_while_somebody_else_had_the_phone_does_not_show_who_wrote_it():
    p, m = _borrowed("its Bo, using her phone this weekend")
    claim = f'QUILL wrote "{ORDER}".'
    assert "somebody else was using the phone" in p.refused(claim, part(claim, "shown", (m, ORDER)))
    name_open = part("QUILL", "open"), part(f'wrote "{ORDER}".', "shown", (m, ORDER))
    assert p.refused(claim, *name_open) == ""
    # a phone nobody is said to have used shows its user as the writer
    p, m = _borrowed("see you at the shop")
    assert p.refused(claim, part(claim, "shown", (m, ORDER))) == ""
    # nor does one whose writer says that nobody uses it
    p, m = _borrowed("i never use this phone")
    assert p.refused(claim, part(claim, "shown", (m, ORDER))) == ""


def test_an_account_with_the_persons_name_in_it_is_not_the_person():
    p, m = _borrowed("Bo here, using her account this weekend", "quill.frames", "Instagram")
    account = f'The account quill.frames sent "{ORDER}".'
    assert p.refused(account, part(account, "shown", (m, ORDER))) == ""
    person = f'Quill sent "{ORDER}".'
    assert "somebody else was using" in p.refused(person, part(person, "shown", (m, ORDER)))


@pytest.mark.parametrize(
    ("said", "day", "covered"),
    [
        ("Bo here, on her insta, using her account until sunday", "03-08 21:00", True),
        ("Bo here, on her insta, using her account until sunday", "03-09 09:00", False),
        ("Bo here, using her account this weekend", "03-08 21:00", True),
        ("Bo here, using her account this weekend", "03-09 09:00", False),
        ("Bo here, using her account til tomorrow", "03-07 21:00", True),
        ("Bo here, using her account til tomorrow", "03-08 09:00", False),
        ("Bo here, using her account", "03-08 21:00", True),  # no end said: three days
        ("Bo here, using her account", "03-10 09:00", False),
    ],
)
def test_somebody_elses_use_ends_when_they_said_it_would(said, day, covered):
    p = Phone()
    w = p.message("03-06 09:00", said, out=True, me="quill.frames", app="Instagram")  # a Friday
    m = p.message(day, ORDER, out=True, me="quill.frames", app="Instagram")
    search = RecordSearch(p.conn)
    assert search.another_writer(m) == (w if covered else "")
    note = search.run("messages", {"text": "frames by noon"}).text
    assert ("this was sent from" in note) is covered


def test_the_use_of_a_login_says_nothing_of_the_phones_own_calls():
    p = Phone()
    w = p.message("03-06 09:00", "Bo here, using her account", out=True, me="quill.frames",
                  app="Instagram")  # fmt: skip
    c = p.call("03-06 10:00")
    assert RecordSearch(p.conn).another_writer(c) == ""
    p.conn.execute("UPDATE messages SET body = 'Bo here, using her phone' WHERE id = ?", (w,))
    assert RecordSearch(p.conn).another_writer(c) == w


# ---------------------------------------------------------------- what "differs" needs


def test_a_claimed_time_that_fits_another_call_read_as_utc_settles_nothing():
    claim = "At 6:00 p.m. on March 4, 2026, NOOR called QUILL."
    p = Phone()
    here = p.call("03-04 18:01")  # QUILL's own call, at the claimed minute or near it
    p.call("03-04 13:00", way="incoming")  # 18:00 UTC, and the way the claim says
    who = part("NOOR called QUILL.", "differs", here)
    when = part("At 6:00 p.m. on March 4, 2026,", "shown", here)
    assert "read as UTC" in p.refused(claim, when, who)
    # the claim says whose time it is, or no other call stands there
    utc = claim.replace("p.m.", "p.m. UTC")
    assert "read as UTC" not in p.refused(
        utc, part("At 6:00 p.m. UTC on March 4, 2026,", "open"), who
    )
    p = Phone()
    here = p.call("03-04 18:01")
    assert p.refused(claim, when, part("NOOR called QUILL.", "differs", here)) == ""


def test_a_call_with_no_time_of_day_in_a_chosen_report_may_be_another_one():
    lasted = "It lasted ten minutes."
    for claim, fidelity, refused in (
        (f"QUILL called NOOR on March 4, 2026. {lasted}", CHOSEN, True),
        (f"QUILL called NOOR at 10:00 a.m. on March 4, 2026. {lasted}", CHOSEN, False),
        (f"QUILL called NOOR on March 4, 2026. {lasted}", FULL, False),
    ):
        p = Phone(fidelity)
        c = p.call("03-04 10:00", 60)
        rest = part(claim.removesuffix(lasted), "shown", c)
        got = p.refused(claim, rest, part(lasted, "differs", c))
        assert ("the claimed call may be another one" in got) is refused, claim
        assert bool(got) is refused, got


def test_quoted_words_inside_a_longer_message_may_be_another_message():
    text = "bring the frames tomorrow and the glass too"
    said = 'QUILL received "bring the frames tomorrow"'
    for claim, fidelity, body, refused in (
        (f"{said} on March 5, 2026.", CHOSEN, text, True),
        (f"{said} at 10:00 a.m. on March 5, 2026.", CHOSEN, text, False),
        (f"{said} on March 5, 2026.", FULL, text, False),
        (f"{said} on March 5, 2026.", CHOSEN, "bring the frames tomorrow", False),
    ):
        p = Phone(fidelity)
        m = p.message("03-04 10:00", body)
        day = "on March 5, 2026."
        rest = part(claim.removesuffix(day), "shown", (m, "bring the frames tomorrow"))
        got = p.refused(claim, rest, part(day, "differs", (m, "bring the frames tomorrow")))
        assert ("only part of the message" in got) is refused, claim
        assert bool(got) is refused, got


def test_a_message_with_other_words_and_another_wrong_detail_is_not_plainly_the_one():
    p = Phone()
    m = p.message("03-04 10:00", "bring the glass tomorrow")
    quote, day = 'QUILL received "bring the frames tomorrow"', "on March 5, 2026."
    cited = m, "bring the glass tomorrow"
    words, when = part(quote, "differs", cited), part(day, "differs", cited)
    assert "may not be the message the claim means" in p.refused(f"{quote} {day}", words, when)
    # one wrong detail, or a time of day that picks the message out
    right = "on March 4, 2026."
    assert p.refused(f"{quote} {right}", words, part(right, "shown", cited)) == ""
    timed = "at 10:00 a.m. on March 5, 2026."
    assert p.refused(f"{quote} {timed}", words, part(timed, "differs", cited)) == ""


# ---------------------------------------------------------------- counts


def test_a_count_below_the_claimed_one_is_open_when_records_name_no_other_side():
    claim = "The log shows five calls with NOOR."
    p = Phone()
    calls = [p.call(f"03-04 1{h}:00") for h in range(3)]
    s = used(p, "calls", **{"with": NOOR})
    assert p.refused(claim, part(claim, "differs", calls[0], searches=[s])) == ""
    p.call("03-04 15:00", 20, way="incoming", far=None)  # a call with no number
    got = p.refused(claim, part(claim, "differs", calls[0], searches=[s]))
    assert "1 other records of the same phone, app and days do not name the other side" in got
    assert p.refused(claim, part(claim, "open", calls[0], searches=[s])) == ""


def test_each_other_does_not_differ_while_one_side_is_tied_to_nobody():
    claim = "At 10:00 a.m. on March 4, 2026, the two phones called each other."
    when, both = "At 10:00 a.m. on March 4, 2026,", "the two phones called each other."
    p = Phone()
    c = p.call("03-04 10:00", far=OTTO)
    answer = part(when, "shown", c), part(both, "differs", c)
    assert "no expert tied one side" in p.refused(claim, *answer)
    p.person("otto", "Otto Lind")
    p.account(OTTO, "Phone", tie="otto")
    assert p.refused(claim, *answer) == ""


@pytest.mark.parametrize(
    ("said", "n"), [("1,200", 1200), ("eighty", 80), ("eighty-one", 81), ("eleven", 11)]
)
def test_a_count_is_read_as_the_claim_writes_it(said, n):
    """More records than the claim counts is a difference; fewer may only be missing."""
    p = Phone()
    first = p.message("03-04 10:00", "note 0")
    start = datetime(2026, 3, 4, 10, 0)
    for i in range(1, n):
        p.message(f"{start + timedelta(minutes=i):%m-%d %H:%M}", f"note {i}")
    claim = f"QUILL received {said} messages from NOOR."

    def differs() -> str:
        s = used(p, "messages", **{"from": NOOR})
        return p.refused(claim, part(claim, "differs", (first, "note 0"), searches=[s]))

    last = f"msg:p1:{n}"
    p.conn.execute("DELETE FROM message_recipients WHERE message_id = ?", (last,))
    p.conn.execute("DELETE FROM messages WHERE id = ?", (last,))
    assert f"fewer than the '{said} messages' claimed" in differs()
    for i in range(2):
        p.message(f"04-04 10:0{i}", "one more")
    assert differs() == ""


def test_a_day_that_ends_a_count_does_not_bound_it():
    p = Phone()
    ids = [p.message(f"03-0{d} 10:00", f"note {d}") for d in (3, 5, 7)]
    s = used(p, "messages", **{"from": NOOR})
    ends = "NOOR sent QUILL three messages, the last on March 7, 2026."
    assert p.refused(ends, part(ends, "shown", (ids[2], "note 7"), searches=[s])) == ""
    on = "NOOR sent QUILL three messages on March 7, 2026."
    assert "the claim counts 'three messages', and 1 of" in p.refused(
        on, part(on, "shown", (ids[2], "note 7"), searches=[s])
    )


# ---------------------------------------------------------------- quotes of marks alone


def test_a_quote_of_marks_alone_must_stand_in_the_record():
    p = Phone()
    m, plain = p.message("03-04 10:00", "??"), p.message("03-04 10:05", "ok")
    claim = 'QUILL received "??" from NOOR.'
    assert p.refused(claim, part(claim, "shown", (m, "??"))) == ""
    assert "the quoted words '??' are not in the records" in p.refused(
        claim, part(claim, "shown", (plain, "ok"))
    )


def test_a_reason_quotes_marks_only_when_they_were_read():
    p = Phone()
    m = p.message("03-04 10:00", "??")
    claim = "QUILL received a message."
    read = RecordSearch(p.conn).run("messages", {}).text
    for why, ok in (('It says "??".', True), ('It says "!!".', False)):
        a = ClaimAnswer.model_validate({"parts": [part(claim, "shown", (m, "??"), why=why)]})
        assert (cs.problems(AnswerCheck(p.conn), claim, a, [read]) == []) is ok, why


# ---------------------------------------------------------------- second entries


def _calls(p: Phone, **filters: str) -> tuple[int, int]:
    f = RecordSearch(p.conn).run("calls", filters)
    return f.total, f.least


def test_a_second_entry_inside_one_app_is_pointed_out():
    p = Phone()
    p.call("03-04 10:00:00", 90)
    p.call("03-04 10:00:05", 85)
    assert _calls(p, app="Phone") == (2, 1)
    assert "may be a second entry" in RecordSearch(p.conn).run("calls", {}).text
    p = Phone()
    p.call("03-04 10:00:00", 0)
    p.call("03-04 10:00:05", 90)  # the entry of its ring, then of the call itself
    assert _calls(p, app="Phone") == (2, 1)
    p = Phone()
    p.call("03-04 10:00:00", 90)
    p.call("03-04 10:05:00", 85)  # a later call
    assert _calls(p, app="Phone") == (2, 2)
    p = Phone()
    p.call("03-04 10:00:00", 0)
    p.call("03-04 10:00:05", 0)  # two tries that nobody took
    assert _calls(p, app="Phone") == (2, 2)


def test_two_spellings_of_one_whatsapp_number_are_one_side():
    p = Phone()
    p.call("03-04 10:00:00", 90, app="WhatsApp", far="16465550122@s.whatsapp.net")
    p.call("03-04 10:00:02", 90, far="(646) 555-0122")
    assert _calls(p) == (2, 1)
    p = Phone()
    p.call("03-04 10:00:00", 90, app="WhatsApp", far="16465550133@s.whatsapp.net")
    p.call("03-04 10:00:02", 0, far="(646) 555-0122")  # somebody else's number
    assert _calls(p) == (2, 2)


def test_a_count_reached_only_with_second_entries_does_not_differ():
    p = Phone()
    a = p.call("03-04 10:00:00", 90)
    p.call("03-04 10:00:05", 85)
    s = used(p, "calls", **{"with": NOOR})
    claim = "QUILL made one call to NOOR."
    assert "holds 'one call'" in p.refused(claim, part(claim, "differs", a, searches=[s]))
    p.call("03-04 12:00:00", 40)  # a second call, however the first two are counted
    s = used(p, "calls", **{"with": NOOR})
    assert p.refused(claim, part(claim, "differs", a, searches=[s])) == ""


# ---------------------------------------------------------------- notes of the search before


@pytest.mark.parametrize(
    ("search", "filters"), [("members", {"chat": "msg:p1:1"}), ("contacts", {"text": "noor"})]
)
def test_an_answer_never_carries_the_notes_of_the_search_before(search, filters):
    p = Phone()
    p.message("03-04 10:00", "hello")
    s = RecordSearch(p.conn)
    clean = RecordSearch(p.conn).run(search, filters).text
    assert "no account is known here as 'Nobody'" in s.run("messages", {"with": "Nobody"}).text
    assert s.run(search, filters).text == clean


# ---------------------------------------------------------------- dates and counts


@pytest.mark.parametrize("days", [{}, {"after": ""}, {"before": "2026-03-10"}])
def test_a_none_that_rests_on_a_search_without_both_dates_is_refused(days):
    p = Phone()
    claim = "There were never any messages with OTTO."
    s = used(p, "messages", **{"with": OTTO, **days})
    assert "it is open" in p.refused(claim, part(claim, "shown", searches=[s]))


def test_a_search_to_the_end_of_time_is_refused_not_raised():
    p = Phone()
    s = {"search": "messages", "filters": {"before": "9999-12-31"}, "found": 0}
    claim = "QUILL sent a message."
    assert "cannot be run" in p.refused(claim, part(claim, "shown", searches=[s]))


def test_a_right_count_on_a_day_written_without_its_year_is_let_through():
    p = Phone()
    ids = [p.message(f"03-04 1{h}:00", f"note {h}") for h in range(3)]
    s = used(p, "messages", **{"from": NOOR, "after": "2026-03-04", "before": "2026-03-04"})
    claim = "NOOR sent QUILL three messages on March 4."
    assert p.refused(claim, part(claim, "shown", (ids[0], "note 0"), searches=[s])) == ""


def test_a_count_other_than_the_one_found_is_not_shown():
    p = Phone()
    first, *_ = [p.message(f"03-04 1{h}:00", f"note {h}") for h in range(3)]
    s = used(p, "messages", **{"from": NOOR, "after": "2026-03-04", "before": "2026-03-04"})
    three, five = (f"NOOR sent QUILL {n} messages on March 4, 2026." for n in ("three", "five"))
    assert p.refused(three, part(three, "shown", (first, "note 0"), searches=[s])) == ""
    assert p.refused(five, part(five, "shown", (first, "note 0"), searches=[s])) != ""


def test_the_number_in_an_items_name_is_not_the_count():
    p = Phone()
    first, *_ = [p.message(f"03-04 1{h}:00", f"note {h}") for h in range(2)]
    s = used(p, "messages", **{"from": NOOR, "after": "2026-03-04", "before": "2026-03-04"})
    claim = "Item 3 recorded 2 messages sent by NOOR on March 4, 2026."
    assert p.refused(claim, part(claim, "shown", (first, "note 0"), searches=[s])) == ""
    lot = p.message("03-04 15:00", "item 4 is sold")
    for n in (3, 4):  # and here it is what the message speaks of
        claim = f"NOOR wrote on March 4, 2026 that Item {n} was sold."
        got = p.refused(claim, part(claim, "shown", (lot, "item 4 is sold")))
        assert (got == "") is (n == 4), got


@pytest.mark.parametrize(("way", "said"), [("outgoing", ""), ("incoming", "went the other way")])
def test_who_called_whom_is_not_shown_by_a_call_the_other_way(way, said):
    p = Phone()
    p.person("otto", "Sam Otto")
    p.account(OTTO, "Phone", tie="otto")
    call = p.call("03-04 10:00", way=way, far=OTTO)
    claim = "QUILL called OTTO on March 4, 2026 at 10:00 a.m."
    out = p.refused(claim, part(claim, "shown", (call, "")))
    assert said in out if said else out == ""


# ---------------------------------------------------------------- names the examiner entered


def test_a_name_the_examiner_gave_a_number_finds_it_and_says_who_called():
    """ "the BURNER" is the document's name for a number that no phone saved under it. It finds
    the number's records, and says of nobody that they called."""
    p = Phone()
    burner = p.call("03-04 10:00", way="incoming", far=OTTO)
    p.call("03-04 12:00", way="incoming")
    name_account(p.conn, OTTO, ["the BURNER"], "expert:T")
    s = RecordSearch(p.conn)
    for who in ("the BURNER", "BURNER", OTTO):
        assert s.run("calls", {"with": who}).total == 1, who
    s.called(next(iter(s.names.account_names)))  # this cache once stood where the names are read
    assert s.run("calls", {"with": "the BURNER"}).total == 1
    claim = "On March 4, 2026, at 10:00 a.m., Quill received a call from the BURNER."
    assert "no expert tied it" in p.refused(claim, part(claim, "shown", burner))
    head = "On March 4, 2026, at 10:00 a.m., Quill received a call"
    tail = " from the BURNER."
    got = p.refused(claim, part(head, "shown", burner), part(tail.strip(), "differs", burner))
    assert "from the BURNER" in got

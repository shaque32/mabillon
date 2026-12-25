"""Wrong answers that look right: one detail of the claim is false and the answer still says
"shown", or a true claim is said to differ. Each table pairs what code refuses with what it must
let through. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from tests.test_claim_search_checks import CHOSEN, NOOR, OTTO, Phone, part, used

HI = "bring the lamp to the shed"


def _phone(**kw: str) -> Phone:
    p = Phone(**kw)
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    p.account(NOOR, tie="noor")
    p.account(OTTO, tie="otto")
    return p


def _shown(p: Phone, claim: str, *ids: str, **kw: object) -> str:
    texts = {i: p.conn.execute("SELECT body FROM messages WHERE id = ?", (i,)) for i in ids}
    cited = [(i, (rows.fetchone() or ("",))[0] or "") for i, rows in texts.items()]
    return p.refused(claim, part(claim, "shown", *cited, **kw))


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("ADEYEMI texted QUILL on March 4, 2026.", ""),
        ("QUILL received a text message from ADEYEMI.", ""),
        ("A message from (646) 555-0122 came to QUILL.", ""),
        ("QUILL texted ADEYEMI on March 4, 2026.", "went the other way"),
        ("ADEYEMI received a text message from QUILL.", "went the other way"),
        ("ADEYEMI was texted by QUILL.", "went the other way"),
        ("LIND texted QUILL on March 4, 2026.", "from somebody else"),
        ("ADEYEMI texted LIND on March 4, 2026.", "went to somebody else"),
        ("QUILL exchanged messages with LIND.", "is with somebody else"),
        ("A message from (646) 555-0133 came to QUILL.", "from somebody else"),
        # what a message says of others is not who sent it
        ("ADEYEMI texted QUILL that Lind called ADEYEMI.", ""),
    ],
)
def test_who_wrote_to_whom_is_as_the_cited_record_says(claim: str, why: str):
    p = _phone()
    text = "lind called me" if "Lind" in claim else HI  # a name told of stands in the message
    got = _shown(p, claim, p.message("03-04 10:00", text))
    assert why in got if why else got == ""


def test_a_contact_is_in_the_phone_whose_file_holds_it():
    p = _phone()
    c = p.conn
    c.execute("INSERT INTO devices VALUES ('dev:p2', 'p1', 'd2', 'Phone', NULL, NULL, NULL)")
    c.execute(
        "INSERT INTO stipulations VALUES ('stip:2', 'device_owner', 'dev:p2', 'person:otto',"
        " 's', 'confirmed', 'expert:T', '2026-01-01T00:00:00Z')"
    )
    c.execute("INSERT INTO contacts VALUES ('contact:1', 'p1', 'c1', 'dev:p2', 'Kay', ?)", (NOOR,))
    assert _shown(p, "LIND's contacts hold (646) 555-0122.", "contact:1") == ""
    got = _shown(p, "QUILL's contacts hold (646) 555-0122.", "contact:1")
    assert "stands in another phone's file" in got


@pytest.mark.parametrize(
    ("app", "claim", "why"),
    [
        ("WhatsApp", "ADEYEMI sent QUILL a WhatsApp message.", ""),
        ("WhatsApp", "ADEYEMI sent QUILL a Telegram message.", "said to be of Telegram"),
        ("WhatsApp", "ADEYEMI sent QUILL a text message.", "a text message is the phone's own"),
        ("SMS", "ADEYEMI sent QUILL a text message.", ""),
        ("SMS", "QUILL has one incoming message.", ""),
        ("SMS", "QUILL has one outgoing message.", "no record it cites is outgoing"),
        ("SMS", "ADEYEMI forwarded QUILL a message.", "says that it was forwarded"),
        ("SMS", "ADEYEMI wrote to QUILL in a group chat.", "stands in a chat of two"),
        ("SMS", "ADEYEMI sent QUILL a message with a photo.", "holds a file"),
        ("SMS", "ADEYEMI told QUILL that a photo was sent.", ""),
    ],
)
def test_what_a_message_says_of_itself(app: str, claim: str, why: str):
    p = _phone()
    if app != "SMS":
        p.account(NOOR, app, tie="noor")
    got = _shown(p, claim, p.message("03-04 10:00", HI, app=app))
    assert why in got if why else got == ""


def test_a_message_that_holds_a_file_or_stands_in_a_group_may_be_said_to():
    p = _phone()
    m = p.message("03-04 10:00", HI)
    p.conn.execute("INSERT INTO attachments VALUES ('a', 'p1', 'a', ?, 'x.jpg', NULL, NULL)", (m,))
    p.conn.execute("INSERT INTO message_recipients VALUES (?, ?, NULL)", (m, f"acc:SMS:{OTTO}"))
    assert _shown(p, "ADEYEMI sent QUILL a photo in a group chat.", m) == ""
    q = _phone()
    fwd = q.message("03-04 10:00", "Fwd: " + HI)
    assert _shown(q, "ADEYEMI forwarded QUILL a message.", fwd) == ""


@pytest.mark.parametrize(
    ("way", "claim", "why"),
    [
        ("missed", "QUILL missed a call from ADEYEMI.", ""),
        ("missed", "ADEYEMI called QUILL, who answered.", "'answered': only an incoming call"),
        ("incoming", "ADEYEMI called QUILL, who answered.", ""),
        ("incoming", "QUILL has a missed call.", "'missed': no call it cites is marked"),
        ("incoming", "ADEYEMI made a video call to QUILL.", "said to be a video one"),
    ],
)
def test_what_a_call_says_of_itself(way: str, claim: str, why: str):
    p = _phone()
    p.account(NOOR, "Phone", tie="noor")
    got = _shown(p, claim, p.call("03-04 10:00", None if way == "missed" else 60, way=way))
    assert why in got if why else got == ""


@pytest.mark.parametrize(
    ("when", "claim", "why"),
    [
        ("10:00", "ADEYEMI texted QUILL at 10:01 a.m.", ""),
        ("10:00", "ADEYEMI texted QUILL at 10:09 a.m.", "within 2 minutes"),
        ("10:00", "ADEYEMI texted QUILL at about 10:04 a.m.", ""),
        ("10:00", "ADEYEMI texted QUILL at about 10:13 a.m.", "within 5 minutes"),
        ("10:07", "ADEYEMI texted QUILL at about 10:00 a.m.", ""),
        ("10:00", "ADEYEMI texted QUILL at 15:00 UTC.", ""),
        ("10:00", "ADEYEMI texted QUILL at 10:00 UTC.", "within 2 minutes"),
        ("10:00", "ADEYEMI texted QUILL at 10:00 AM (UTC-05:00).", ""),
        ("10:00", "ADEYEMI texted QUILL on Wednesday, March 4, 2026.", ""),
        ("10:00", "ADEYEMI texted QUILL on Friday, March 4, 2026.", "was not a Friday"),
        ("10:00", "ADEYEMI texted QUILL on a Friday.", "is of a Friday"),
    ],
)
def test_a_time_and_a_weekday_are_those_of_the_record(when: str, claim: str, why: str):
    p = _phone()
    got = _shown(p, claim, p.message(f"03-04 {when}", HI))
    assert why in got if why else got == ""


def test_the_year_of_a_searched_day_counts():
    p = _phone()
    m = p.message("03-04 10:00", HI)
    s = [used(p, "messages", after="2026-03-04", before="2026-03-04")]
    assert _shown(p, "ADEYEMI texted QUILL on March 4, 2026.", m, searches=s) == ""
    got = _shown(p, "ADEYEMI texted QUILL on March 4, 2025.", m, searches=s)
    assert "is dated March 4, 2025" in got


def test_a_none_a_first_and_a_last_rest_on_a_search_that_shows_it():
    p = _phone()
    a, b = p.message("03-04 10:00", HI), p.message("03-05 10:00", "done")
    all_, none = used(p, "messages"), used(p, "messages", after="2026-03-06")
    claim = "ADEYEMI sent QUILL no messages after March 5, 2026."
    assert "rests on no search" not in _shown(p, claim, searches=[none])
    assert "rests on no search that finds nothing" in _shown(p, claim, a, searches=[all_])
    got = _shown(p, "ADEYEMI's last message to QUILL.", b, searches=[all_])
    assert "speaks for more than the records it cites" in got
    assert "rests on no search" in _shown(p, "ADEYEMI's last message to QUILL.", b)
    p.message("02-20 10:00", HI), p.message("04-01 10:00", HI)
    days = used(p, "messages", app="SMS", after="2026-03-03", before="2026-03-06")
    last = "ADEYEMI's last message to QUILL between March 3 and March 6, 2026."
    assert _shown(p, last, b, searches=[days]) == ""
    assert "also holds later ones" in _shown(p, last, a, searches=[days])
    first = "QUILL's first message from ADEYEMI between March 3 and March 6, 2026."
    assert "also holds earlier ones" in _shown(p, first, b, searches=[days])


def test_the_time_between_two_records():
    p = _phone()
    a, b = p.message("03-04 10:00", HI), p.message("03-04 10:10", "done")
    assert _shown(p, "ADEYEMI texted QUILL twice, the second ten minutes later.", a, b) == ""
    got = _shown(p, "ADEYEMI texted QUILL twice, the second three minutes later.", a, b)
    assert "stand 'three minutes' apart" in got


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("QUILL has three calls: two outgoing and one incoming.", ""),
        (
            "QUILL has three calls: one outgoing and two incoming.",
            "counts 'one outgoing', and 2 of",
        ),
        ("QUILL has at least two calls.", ""),
        ("QUILL has no fewer than three calls.", ""),
        ("QUILL has at least five calls.", "counts 'five calls', and 3 of"),
        ("QUILL has two calls.", "the claim counts 'two calls'"),
        ("QUILL has five (5) calls.", "the claim counts 'five calls'"),
    ],
)
def test_a_count_is_checked_with_its_bound_and_its_directions(claim: str, why: str):
    p = _phone()
    ids = [p.call("03-04 10:00"), p.call("03-05 10:00"), p.call("03-06 10:00", way="incoming")]
    got = _shown(p, claim, *ids, searches=[used(p, "calls")])
    assert why in got if why else got == ""


def test_a_count_cut_from_what_it_counts_is_still_checked():
    p = _phone()
    ids = [p.call("03-04 10:00"), p.call("03-05 10:00")]
    for number, why in (("two", ""), ("nine", "the claim counts 'nine calls'")):
        first, rest = f"QUILL logged {number}", " calls."
        got = p.refused(
            first + rest,
            part(first, "shown", *ids, searches=[used(p, "calls")]),
            part(rest, "shown", *ids),
        )
        assert why in got if why else got == ""


def test_a_minute_and_a_half():
    p = _phone()
    assert _shown(p, "QUILL made a call of a minute and a half.", p.call("03-04 10:00", 92)) == ""
    got = _shown(p, "QUILL made a call of two and a half minutes.", p.call("03-05 10:00", 60))
    assert "lasted two and a half minutes" in got


def test_words_quoted_across_two_parts_are_both_checked():
    p = _phone()
    m = p.message("03-04 10:00", HI)
    for last, why in (("shed", ""), ("barn", "are not in the records it cites")):
        a, b = 'ADEYEMI wrote "bring the lamp', f' to the {last}."'
        got = p.refused(a + b, part(a, "shown", (m, HI)), part(b, "shown", (m, HI)))
        assert why in got if why else got == ""


def test_a_record_beside_the_claimed_one_does_not_lend_its_details():
    p = _phone()
    a, b = p.message("03-04 10:00", HI), p.message("03-05 15:30", "done")
    assert _shown(p, f'ADEYEMI wrote "{HI}" on March 4, 2026.', a, b) == ""
    got = _shown(p, f'ADEYEMI wrote "{HI}" on March 5, 2026.', a, b)
    assert "is dated March 5, 2026" in got


# ---------------------------------------------------------------- what is said to differ


def _differs(p: Phone, start: str, detail: str, mid: str, **kw: object) -> str:
    body = p.conn.execute("SELECT body FROM messages WHERE id = ?", (mid,)).fetchone()
    cited = (mid, body[0] if body else "")
    return p.refused(
        start + detail, part(start, "shown", cited), part(detail, "differs", cited, **kw)
    )


def test_a_detail_the_cited_record_holds_does_not_differ():
    p = _phone()
    m = p.message("03-04 10:00", HI)
    start = "ADEYEMI texted QUILL "
    assert "does not differ" in _differs(p, start, "on March 4, 2026.", m)
    assert "does not differ" in _differs(p, start, "at 10:00 a.m.", m)
    # another day differs only for a message that the claim marks as the very one
    assert _differs(p, f'{start}"{HI}" ', "on March 7, 2026.", m) == ""
    assert "marks it as the very message" in _differs(p, start, "on March 7, 2026.", m)


def test_a_record_that_fits_the_claim_better_is_the_one_it_means():
    p = _phone(fidelity=CHOSEN)
    p.account(NOOR, "Phone", tie="noor")
    near, right = p.call("03-04 10:00", 60), p.call("03-04 10:30", 300)
    start, length = "QUILL called ADEYEMI at 10:30 a.m. on March 4, 2026, ", "for five minutes."
    assert f"{right} stands between" in p.refused(
        start + length, part(start, "shown", near), part(length, "differs", near)
    )
    wrong = "for nine minutes."
    assert "stands between" not in _differs(p, start, wrong, right)
    q = _phone()
    other, said = q.message("03-04 10:00", "done"), q.message("03-04 12:00", HI)
    claim, day = f'ADEYEMI texted QUILL "{HI}"', " on March 9, 2026."
    got = q.refused(claim + day, part(claim, "open"), part(day, "differs", (other, "done")))
    assert f"{said} holds the very words" in got
    assert _differs(q, claim, day, said) == ""


def test_a_count_the_search_finds_does_not_differ():
    p = _phone()
    ids = [p.call("03-04 10:00"), p.call("03-05 10:00")]
    for claim, why in (
        ("The log holds two calls.", "holds 'two calls' as the claim counts it"),
        ("The log holds five calls.", ""),
    ):
        got = p.refused(claim, part(claim, "differs", *ids, searches=[used(p, "calls")]))
        assert why in got if why else got == ""


def test_an_apps_message_may_be_texted_but_is_no_text_message():
    p = _phone()
    m = p.message("03-04 10:00", HI, app="WhatsApp")
    assert _shown(p, "On March 4, 2026, the number +1 (646) 555-0122 texted that.", m) == ""
    said = _shown(p, "On March 4, 2026, +1 (646) 555-0122 sent a text message.", m)
    assert "whether it is a text message is open" in said

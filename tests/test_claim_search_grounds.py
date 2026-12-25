"""What a part called "shown" may rest on (core/audit/claim_who.py and claim_reach.py): who is on
a side only from the record itself, and a first, an only or a never only from a search that would
have found the others. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.record_search import RecordSearch
from tests.test_claim_search_checks import CHOSEN, NOOR, OTTO, Phone, part, used

HI = "bring the lamp to the shed"


def _phone(**kw: str) -> Phone:
    p = Phone(**kw)
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    for app in ("SMS", "Phone", "Line"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    return p


def _blank(p: Phone, mid: str, way: str = "unknown", sender: str | None = None) -> str:
    """Takes the sides out of a stored message, as some exports leave them."""
    p.conn.execute(
        "UPDATE messages SET direction = ?, sender_account_id = ? WHERE id = ?", (way, sender, mid)
    )
    p.conn.execute("DELETE FROM message_recipients WHERE message_id = ?", (mid,))
    return mid


def _shown(p: Phone, claim: str, *ids: str, words: str = "", **kw: object) -> str:
    cited = [
        (i, (p.conn.execute("SELECT body FROM messages WHERE id = ?", (i,)).fetchone() or ("",))[0])
        for i in ids
    ]
    finding = str(kw.pop("finding", "shown"))
    return p.refused(claim, part(words or claim, finding, *cited, **kw))


# ---------------------------------------------------------------- who


@pytest.mark.parametrize(
    ("claim", "why"),
    [
        ("ADEYEMI wrote to QUILL over Line.", "'ADEYEMI' is not shown"),
        ("QUILL received a Line message.", "is not shown"),
        ("QUILL wrote on Line.", "is not shown"),
        ("A Line user wrote it.", "'A Line user' is not shown"),
        ("She wrote it on Line.", "'She' is not shown"),
        ("Marta wrote it on Line.", "'Marta' is not shown"),
        ("shed.fan22 wrote it on Line.", "'shed.fan22' is not shown"),
        ('"bring the lamp to the shed"', ""),
        ('At 10:00 a.m. on March 4, 2026, a Line entry read "bring the lamp to the shed".', ""),
        ("A Line message on the phone speaks of a lamp.", ""),
    ],
)
def test_a_record_with_no_sender_never_shows_who_wrote_it(claim: str, why: str):
    """Nor in a chat of two, where every other message is from one of them."""
    p = _phone()
    p.message("03-04 09:58", "are you there", app="Line")
    p.message("03-04 09:59", "yes", app="Line", out=True)
    got = _shown(p, claim, _blank(p, p.message("03-04 10:00", HI, app="Line")))
    assert why in got if why else got == ""


def test_the_phones_own_side_is_known_by_the_direction_alone():
    p = _phone()
    sent = _blank(p, p.message("03-04 10:00", HI, app="Line", out=True), "outgoing")
    assert _shown(p, "QUILL wrote it on Line.", sent) == ""
    assert "'ADEYEMI' is not shown" in _shown(p, "QUILL wrote to ADEYEMI on Line.", sent)
    got = _blank(p, p.message("03-04 10:05", HI, app="Line"), "incoming")
    assert "names nobody on the other side" in _shown(p, "ADEYEMI wrote it on Line.", got)
    assert _shown(p, "QUILL received it on Line.", got) == ""


def test_a_chat_kept_under_an_account_names_the_other_side():
    """The record's own chat id is that account: nothing is read from who else wrote there."""
    p, app = _phone(), "Telegram"
    p.account(NOOR, app, tie="noor")
    m = _blank(p, p.message("03-04 10:00", HI, app=app, out=True), "outgoing")
    p.conn.execute("PRAGMA foreign_keys = OFF")
    chat = f"thr:p1:{app}:chat:{NOOR}"
    p.conn.execute("INSERT INTO threads VALUES (?, 'p1', 'x', 'dev:p1', ?, NULL)", (chat, app))
    p.conn.execute("UPDATE messages SET thread_id = ? WHERE id = ?", (chat, m))
    assert "its chat is kept under" in RecordSearch(p.conn).line(m)
    assert _shown(p, "QUILL wrote to ADEYEMI on Telegram.", m) == ""
    assert "does not name 'LIND'" in _shown(p, "QUILL wrote to LIND on Telegram.", m)


def test_the_words_that_say_who_cannot_be_hidden_in_another_part():
    p = _phone()
    named = p.message("03-04 09:58", "are you there", app="Line")
    m = _blank(p, p.message("03-04 10:00", HI, app="Line"))
    claim = "ADEYEMI wrote it on Line."
    got = p.refused(
        claim,
        part("ADEYEMI", "shown", (named, "are you there")),
        part("wrote it on Line.", "shown", (m, HI)),
    )
    assert "parts of one clause rest on two records" in got


def test_a_side_nobody_is_on_differs_from_no_name():
    p = _phone()
    m = _blank(p, p.message("03-04 10:00", HI, app="Line"))
    claim = 'LIND wrote "bring the lamp to the shed" on Line.'
    got = p.refused(
        claim,
        part("LIND wrote", "differs", (m, HI)),
        part('"bring the lamp to the shed" on Line.', "shown", (m, HI)),
    )
    assert "does not say who that side was" in got


def test_a_count_for_one_person_does_not_take_in_calls_that_name_nobody():
    p = _phone()
    a = p.call("03-04 10:00", way="incoming")
    b = p.call("03-04 11:00", way="incoming", far=None)
    s = used(p, "calls", after="2026-03-04", before="2026-03-04")
    claim = "ADEYEMI made two calls on March 4, 2026."
    got = p.refused(
        claim,
        part("ADEYEMI made", "shown", a),
        part("two calls on March 4, 2026.", "shown", a, b, searches=[s]),
    )
    assert "name nobody on the other side, so how many were with one person is open" in got
    assert _shown(p, "The log holds two calls on March 4, 2026.", a, b, searches=[s]) == ""


def test_a_name_the_case_has_for_nobody_is_not_shown_as_the_sender():
    p = _phone()
    m = p.message("03-04 10:00", "its Marta, " + HI)
    assert "does not name 'Marta' as the sender" in _shown(p, "Marta texted QUILL.", m)
    assert _shown(p, "Someone giving the name Marta texted QUILL.", m) == ""


# ---------------------------------------------------------------- reach


@pytest.mark.parametrize(
    "claim",
    [
        "It was the first call QUILL ever got from ADEYEMI.",
        "ADEYEMI always called QUILL at ten.",
        "ADEYEMI usually called QUILL at ten.",
        "ADEYEMI called QUILL every day.",
        "ADEYEMI no longer called QUILL.",
        "ADEYEMI called QUILL for the first time.",
    ],
)
def test_what_no_file_can_show_is_open_even_over_a_full_period(claim: str):
    p = _phone()
    p.call("03-01 10:00", way="incoming", far=OTTO)
    c = p.call("03-04 10:00", way="incoming")
    p.call("03-09 10:00", way="incoming", far=OTTO)
    s = used(p, "calls", app="Phone", after="2026-03-02", before="2026-03-06")
    assert "no file can show" in _shown(p, claim, c, searches=[s])


@pytest.mark.parametrize(
    ("said", "ok"),
    [
        ("ADEYEMI's first call to QUILL between March 2 and March 6, 2026 was a short one.", True),
        ("The only call between March 2 and March 6, 2026 was from ADEYEMI.", True),
        ("ADEYEMI's first call to QUILL was on March 4, 2026.", False),
        ("The only call in QUILL's log was from ADEYEMI.", False),
        ("ADEYEMI's calls to QUILL began on March 4, 2026.", False),
        ("A string of calls that began on March 4, 2026 was from ADEYEMI.", False),
        ("Contact between ADEYEMI and QUILL began at 10:00 a.m. on March 4, 2026.", False),
        ("ADEYEMI stopped calls to QUILL on March 4, 2026.", False),
        ("All calls to QUILL were from ADEYEMI.", False),
        ("Most calls to QUILL were from ADEYEMI.", False),
    ],
)
def test_a_first_an_only_or_an_all_needs_a_search_that_would_find_the_others(said: str, ok: bool):
    for full in ("full_extraction", CHOSEN):
        p = _phone(fidelity=full)
        p.call("03-01 10:00", way="incoming", far=OTTO)
        c = p.call("03-04 10:00", way="incoming")
        p.call("03-09 10:00", way="incoming", far=OTTO)
        s = used(p, "calls", app="Phone", after="2026-03-02", before="2026-03-06")
        got = _shown(p, said, c, searches=[s])
        assert (got == "") == (ok and full != CHOSEN), got
        assert got == "" or "speaks for more than the records it cites" in got
        assert "rests on no search" in _shown(p, said, c)


def test_a_reason_that_rests_on_what_was_not_found_is_held_to_the_same():
    """Whatever words the claim has for it."""
    p = _phone()
    c = p.call("03-04 10:00", way="incoming")
    claim = "ADEYEMI's debuting call to QUILL came on March 4, 2026."
    why = "The log holds this call and no earlier call from that number."
    assert "'no earlier call' speaks for more" in _shown(p, claim, c, why=why)


@pytest.mark.parametrize(
    "claim",
    [
        "ADEYEMI called QUILL twice. The first came at 10:00 a.m. and the last at 11:00 a.m.",
        "ADEYEMI called QUILL twice, and the last call lasted only 60 seconds.",
        "ADEYEMI called QUILL twice; the first of them began at 10:00 a.m.",
    ],
)
def test_an_order_among_the_records_just_counted_is_no_reach(claim: str):
    p = _phone()
    a, b = p.call("03-04 10:00", way="incoming"), p.call("03-04 11:00", way="incoming")
    s = used(p, "calls", after="2026-03-04", before="2026-03-04")
    assert "speaks for more" not in _shown(p, claim, a, b, searches=[s])


def test_what_a_message_says_of_firsts_is_the_messages_own_words():
    p = _phone()
    m = p.message("03-04 10:00", "that was my first time there, only two came")
    assert _shown(p, "ADEYEMI told QUILL that it was the first time there.", m) == ""

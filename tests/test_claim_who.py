"""Who a part called "shown" or "differs" may put on a side (core/audit/claim_who.py): only whom
the records it cites store there. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_who import Reading
from core.audit.record_search import RecordSearch
from tests.test_claim_search_checks import NOOR, OTTO, VERA, Phone, part

HI = "bring the lamp to the shed"
ELSE = ("from somebody else", "to somebody else", "with somebody else", "the other way")


def _phone(noor: str = "Noor Adeyemi") -> Phone:
    p = Phone()
    p.person("noor", noor)
    p.person("otto", "Otto Lind")
    for app in ("SMS", "Phone", "Line", "Telegram"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    return p


def _sides(p: Phone, mid: str, way: str, sender: str | None = None, *to: str) -> str:
    """Leaves a stored message only the direction and the sides given."""
    p.conn.execute(
        "UPDATE messages SET direction = ?, sender_account_id = ? WHERE id = ?", (way, sender, mid)
    )
    p.conn.execute("DELETE FROM message_recipients WHERE message_id = ?", (mid,))
    for a in to:
        p.conn.execute("INSERT INTO message_recipients VALUES (?, ?, NULL)", (mid, a))
    return mid


def _group(p: Phone, *to: str) -> str:
    """A message of Noor's in a Telegram group, which stores as its receivers those given."""
    p.conn.execute("PRAGMA foreign_keys = OFF")
    p.conn.execute("INSERT INTO threads VALUES ('g', 'p1', 'g', 'dev:p1', 'Telegram', 'Boats')")
    ids = []
    for far, text in ((OTTO, "here"), (NOOR, HI)):
        m = p.message("03-04 10:00", text, app="Telegram", far=far)
        p.conn.execute("UPDATE messages SET thread_id = 'g' WHERE id = ?", (m,))
        ids.append(m)
    p.account(VERA, "Telegram", own=True)
    return _sides(p, ids[1], "incoming", f"acc:Telegram:{NOOR}", *(f"acc:Telegram:{t}" for t in to))


def _one(p: Phone, words: str, finding: str, *ids: str, **kw: object) -> dict:
    texts = [p.conn.execute("SELECT body FROM messages WHERE id = ?", (i,)).fetchone() for i in ids]
    return part(
        words, finding, *[(i, t[0] if t else "") for i, t in zip(ids, texts, strict=True)], **kw
    )


def _check(p: Phone, claim: str, *ids: str, finding: str = "shown", **kw: object) -> str:
    return p.refused(claim, _one(p, claim, finding, *ids, **kw))


# ---------------------------------------------------------------- every name, every record


@pytest.mark.parametrize(
    "claim",
    [
        "LIND texted QUILL about the lamp.",
        "QUILL texted ADEYEMI about the lamp.",
        "QUILL dropped ADEYEMI a line about the lamp.",  # a verb no list holds
        "A text bound for LIND spoke of the lamp.",
        "QUILL heard about the lamp by text from 646-555-0133.",
        "Marta told QUILL to bring the lamp.",
        "Marta, using the number 646-555-0122, texted QUILL.",
        "QUILL and LIND exchanged texts about the lamp.",
        "LIND's text to QUILL was about the lamp.",
        "The text about the lamp came to QUILL from LIND.",
    ],
)
def test_a_name_counts_wherever_it_stands_and_whatever_the_verb(claim: str) -> None:
    p = _phone()
    got = _check(p, claim, p.message("03-04 10:00", HI))
    assert any(x in got for x in ELSE), got


@pytest.mark.parametrize(
    "claim",
    [
        "ADEYEMI told QUILL to bring the lamp.",
        "ADEYEMI texted QUILL that LIND wanted the lamp.",  # what a text says is no side
        "QUILL got a text about the lamp from the number 646-555-0122.",
        "The phone received a text from ADEYEMI about the lamp.",
        "ADEYEMI asked him to bring the lamp.",
        "Someone texted QUILL about the lamp.",
        "The Samsung phone holds a text in which ADEYEMI told QUILL to bring the lamp.",
        "Special Agent Rowe reviewed the phone and found that ADEYEMI texted QUILL about a lamp.",
        "ADEYEMI, by way of a 10-word text on March 4, 2026, told QUILL to bring the lamp.",
        "The text about the lamp was sent by the other party.",
    ],
)
def test_who_the_record_stores_is_shown(claim: str) -> None:
    p = _phone()
    assert _check(p, claim, p.message("03-04 10:00", HI)) == ""


def test_every_record_a_part_cites_must_fit() -> None:
    p = _phone()
    a = p.message("03-04 10:00", HI)
    b = p.message("03-04 11:00", "ok", far=OTTO)
    claim = "ADEYEMI texted QUILL about the lamp on March 4, 2026."
    assert _check(p, claim, a) == ""
    assert b in _check(p, claim, a, b)
    both = "ADEYEMI texted QUILL at 10:00 a.m. and LIND texted him at 11:00 a.m."
    assert _check(p, both, a, b) == ""


def test_two_called_one_after_the_other_each_have_their_own_call() -> None:
    p = _phone()
    a, b = p.call("03-04 20:10"), p.call("03-04 21:00", far=OTTO)
    claim = "On March 4, 2026, QUILL called ADEYEMI and then LIND."
    assert _check(p, claim, a, b) == ""
    c = p.call("03-04 21:30", far=OTTO, way="incoming")
    assert "LIND" in _check(p, claim, a, c)


@pytest.mark.parametrize("name", ["April", "May", "June"])
def test_a_name_that_is_also_a_month_is_a_name_where_the_case_knows_it(name: str) -> None:
    p = _phone(f"{name} Adeyemi")
    claim = f"{name} texted QUILL on March 4, 2026."
    assert _check(p, claim, p.message("03-04 10:00", HI)) == ""
    assert "somebody else" in _check(p, claim, p.message("03-04 11:00", HI, far=OTTO))


# ---------------------------------------------------------------- one event, one record


def test_the_parts_of_one_clause_rest_on_one_record() -> None:
    p = _phone()
    a = p.message("03-04 10:00", HI)
    b = p.message("03-04 11:00", "ok will do")
    who, when = "ADEYEMI texted QUILL ", "at 11:00 a.m. on March 4, 2026."
    split = p.refused(who + when, _one(p, who, "shown", a), _one(p, when, "shown", b))
    assert "parts of one clause rest on two records" in split
    assert p.refused(who + when, _one(p, who, "shown", b), _one(p, when, "shown", b)) == ""


def test_a_part_to_confirm_may_cite_what_points_to_the_person() -> None:
    p = _phone()
    p.account("+16465550199", "SMS")
    a = p.message("03-04 10:00", "this is Marta", far="+16465550199")
    b = p.message("03-04 11:00", HI, far="+16465550199")
    ask = {"account": "SMS +16465550199", "person": "MARTA", "because": f"{a} says so"}
    claim = 'MARTA texted QUILL "bring the lamp to the shed".'
    parts = (
        _one(p, "MARTA", "confirm", a, b, confirm=ask),
        _one(p, ' texted QUILL "bring the lamp to the shed".', "shown", b),
    )
    assert p.refused(claim, *parts) == ""


# ---------------------------------------------------------------- what somebody said


@pytest.mark.parametrize(
    "teller",
    [
        "Special Agent Rowe noted",
        "SA Rowe advised",
        "The detective stated",
        "The affidavit states",
        "I observed",
        "The report says",
    ],
)
def test_what_an_agent_or_a_report_says_is_the_claims_own(teller: str) -> None:
    p = _phone()
    m = p.message("03-04 10:00", HI)
    assert "LIND" in _check(p, f"{teller} that LIND texted QUILL about a lamp.", m)
    assert _check(p, f"{teller} that ADEYEMI texted QUILL about a lamp.", m) == ""


def test_what_was_said_in_a_call_is_in_no_log() -> None:
    p = _phone()
    c = p.call("03-04 20:10")
    assert _check(p, "QUILL called ADEYEMI at 8:10 p.m. on March 4, 2026.", c) == ""
    assert _check(p, "QUILL told ADEYEMI at 8:10 p.m. on March 4, 2026 about the lamp.", c)


# ---------------------------------------------------------------- blank sides and directions


@pytest.mark.parametrize(
    ("way", "claim", "passes"),
    [
        ("incoming", "ADEYEMI told QUILL on Line to bring the lamp.", False),
        ("incoming", "QUILL received a Line message about the lamp.", True),
        ("incoming", "An unknown sender told QUILL on Line to bring the lamp.", True),
        ("outgoing", "QUILL told ADEYEMI on Line to bring the lamp.", False),
        ("outgoing", "The user of the TARGET PHONE sent a Line message about a lamp.", True),
        ("unknown", "QUILL sent a Line message about a lamp.", False),
        ("unknown", "The user composed the Line message about the lamp.", False),
        ("unknown", "It was QUILL who wrote about the lamp on Line.", False),
        ("unknown", "The phone holds a Line message about a lamp and a shed.", True),
    ],
)
def test_nobody_is_on_a_side_the_record_leaves_blank(way: str, claim: str, passes: bool) -> None:
    p = _phone()
    p.message("03-04 09:58", "are you there", app="Line")  # Noor wrote here before
    m = _sides(p, p.message("03-04 10:00", HI, app="Line"), way)
    assert (_check(p, claim, m) == "") is passes


def test_a_group_shows_only_the_receivers_its_record_stores() -> None:
    claim = "ADEYEMI told LIND on Telegram to bring the lamp."
    p = _phone()
    assert "'LIND'" in _check(p, claim, _group(p))
    p = _phone()
    assert _check(p, claim, _group(p, VERA, OTTO)) == ""
    p = _phone()
    alone = "ADEYEMI told LIND alone on Telegram to bring the lamp."
    assert "group chat" in _check(p, alone, _group(p, VERA, OTTO))


def test_a_number_written_two_ways_makes_no_group() -> None:
    p = _phone()
    p.message("03-04 09:00", "hi", far=NOOR.removeprefix("+1"))
    m = p.message("03-04 10:00", HI)
    assert not (s := RecordSearch(p.conn)).is_group(s.row(m))


# ---------------------------------------------------------------- roles, forwards, differs


@pytest.mark.parametrize(
    "who", ["The supplier", "QUILL's landlord", "ADEYEMI, QUILL's landlord,", "A co-conspirator"]
)
def test_what_somebody_is_to_somebody_is_in_no_record(who: str) -> None:
    p = _phone()
    m = p.message("03-04 10:00", HI)
    assert "no record says that a side" in _check(p, f"{who} told QUILL to bring the lamp.", m)


def test_a_role_beside_a_name_can_be_a_part_of_its_own() -> None:
    p = _phone()
    m = p.message("03-04 10:00", HI)
    words = ("ADEYEMI", ", the supplier,", " told QUILL to bring the lamp.")
    finds = ("shown", "open", "shown")
    parts = [_one(p, w, f, m) for w, f in zip(words, finds, strict=True)]
    assert p.refused("".join(words), *parts) == ""


def test_the_author_of_forwarded_words_is_open() -> None:
    p = _phone()
    m = p.message("03-04 10:00", HI)
    wrote, sent = 'ADEYEMI wrote "bring the lamp to the shed".', "ADEYEMI sent QUILL a text."
    assert _check(p, wrote, m) == ""
    p.conn.execute("UPDATE messages SET forwarded = 1 WHERE id = ?", (m,))
    assert "passes on somebody's words" in _check(p, wrote, m)
    assert _check(p, sent, m) == ""
    assert "marks this message as forwarded" in RecordSearch(p.conn).line(m)


def test_only_somebody_else_on_that_side_differs() -> None:
    claim = "LIND told QUILL to bring the lamp."
    p = _phone()
    assert _check(p, claim, p.message("03-04 10:00", HI), finding="differs") == ""
    p = _phone()
    m = _sides(p, p.message("03-04 10:00", HI, app="Line"), "incoming")
    assert "cannot differ" in _check(p, claim, m, finding="differs")


def test_the_reason_for_a_part_is_held_to_its_records_too() -> None:
    p = _phone()
    m = p.message("03-04 10:00", HI)
    claim = "A text about the lamp came in on March 4, 2026."
    assert _check(p, claim, m, why="ADEYEMI sent it.") == ""
    assert "the reason says who" in _check(p, claim, m, why="LIND sent this text to QUILL.")


def test_a_reading_puts_each_name_on_its_side() -> None:
    p = _phone()
    p.message("03-04 10:00", HI)
    read = Reading(RecordSearch(p.conn), "QUILL called ADEYEMI, and LIND texted QUILL.")
    named = [(read.claim[x.start : x.end], x.side) for x in read.people]
    assert named == [("QUILL", "sent"), ("ADEYEMI", "got"), ("LIND", "sent"), ("QUILL", "got")]
    assert len(read.events) == 2

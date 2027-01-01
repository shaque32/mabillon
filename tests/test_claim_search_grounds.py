"""What a part called "shown" may rest on (core/audit/claim_who.py and claim_reach.py): who is on
a side only from the record itself, and a first, an only or a never only from a search that would
have found the others. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.record_search import RecordSearch
from tests.test_claim_search_checks import CHOSEN, NOOR, OTTO, VERA, Phone, part, used
from ui.pages import _kept_under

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


def _kept(
    p: Phone, app: str, key: str, *, tie: str = "", title: str | None = None, way: str = "outgoing",
    also: tuple[tuple[str, str], ...] = (), kind: str = "leapp", shown: str = "",
) -> str:  # fmt: skip
    """A message with no other side in a chat that the source keeps under `key`. `also` stores
    more messages of that chat, each with its direction and the account of its other side."""
    p.conn.execute("PRAGMA foreign_keys = OFF")
    p.conn.execute("UPDATE sources SET kind = ?", (kind,))
    have = {i for (i,) in p.conn.execute("SELECT id FROM accounts")}
    for ident in dict.fromkeys((key, *(x for _, x in also))):
        if f"acc:{app}:{ident}" not in have:
            p.account(ident, app, tie=tie if ident == key else "")
    if shown:
        p.conn.execute("UPDATE accounts SET display_name = ? WHERE identifier = ?", (shown, key))
    chat = f"thr:p1:{app}:chat:{key}"
    p.conn.execute("INSERT INTO threads VALUES (?, 'p1', 'x', 'dev:p1', ?, ?)", (chat, app, title))
    m = _blank(p, p.message("03-04 10:00", HI, app=app, out=way == "outgoing"), way)
    more = [p.message("03-04 09:00", "hm", app=app, out=w == "outgoing", far=x) for w, x in also]
    for i in (m, *more):
        p.conn.execute("UPDATE messages SET thread_id = ? WHERE id = ?", (chat, i))
    return m


WA = "16465550122@s.whatsapp.net"
KIK = "noor_k@talk.kik.com"


@pytest.mark.parametrize(
    ("app", "key", "also"),
    [
        ("WhatsApp", WA, ()),
        ("WhatsApp", "220011223344556@lid", ()),
        ("Telegram", "5550122001", (("incoming", "5550122001"),)),
        ("Kik", KIK, (("incoming", KIK),)),
        ("Facebook Messenger", "100055501220", (("outgoing", "100055501220"),)),
    ],
)
def test_a_sent_message_went_to_the_account_its_chat_is_kept_under(app, key, also):  # noqa: ANN001
    p = _phone()
    m = _kept(p, app, key, tie="noor", also=also)
    search = RecordSearch(p.conn)
    assert "its chat is kept under" in search.line(m)
    assert [i for i, _ in search.kept_under([m])] == [m]
    assert _shown(p, f"QUILL sent ADEYEMI a message on {app}.", m) == ""
    assert "does not name 'LIND'" in _shown(p, f"QUILL wrote to LIND on {app}.", m)
    for word in ("received", "got"):  # "sent to" is all that it shows
        assert _shown(p, f"ADEYEMI {word} it on {app}.", m), word


ONE = (("incoming", "5550122001"),)


@pytest.mark.parametrize(
    ("app", "key", "kw"),
    [
        ("WhatsApp", "120363041234567890@g.us", {}),  # a group
        ("WhatsApp", "status@broadcast", {}),
        ("WhatsApp", "16465550122@broadcast", {}),  # a list
        ("WhatsApp", "120363041234567890@newsletter", {}),
        ("WhatsApp", WA, {"also": (("incoming", "16465550133@s.whatsapp.net"),)}),  # renumbered
        ("WhatsApp", WA, {"way": "incoming"}),  # a blank sender, always
        ("WhatsApp", WA, {"way": "unknown"}),
        ("WhatsApp", WA, {"kind": "ufdr"}),  # its importer may work the direction out
        ("Telegram", "5550122001", {}),  # stored on no other message of the chat
        ("Telegram", "-1005550122001", {"also": (("incoming", "-1005550122001"),)}),
        ("Telegram", "5550122001", {"also": ONE, "title": "Dock news channel"}),
        ("Telegram", "5550122001", {"also": ONE, "shown": "ParcelBot"}),
        ("Telegram", "5550122001", {"also": ONE, "title": "Saved Messages"}),
        ("Telegram", "777000", {"also": (("incoming", "777000"),)}),
        ("Telegram", "5550122001", {"also": (*ONE, ("incoming", "5550122002"))}),  # merged
        ("Telegram", "5550122009", {"also": ONE}),  # a group where one other person wrote
        ("Kik", "1100229988_g@groups.kik.com", {"also": (("incoming", KIK),)}),
        ("Signal", WA, {}),  # an app that is not known to keep its chats so
    ],
)
def test_no_other_chat_id_says_who_got_a_message(app, key, kw):  # noqa: ANN001
    p = _phone()
    m = _kept(p, app, key, tie="noor", **kw)
    search = RecordSearch(p.conn)
    assert "is kept under" not in search.line(m) and not search.kept_under([m])
    assert _shown(p, f"QUILL wrote to ADEYEMI on {app}.", m)
    assert _shown(p, f"ADEYEMI wrote to QUILL on {app}.", m)


def test_the_claim_page_says_how_the_recipient_is_known():
    p = _phone()
    m = _kept(p, "WhatsApp", WA, tie="noor")
    assert [i for i, _ in _kept_under(p.conn, [m])] == [m]
    assert _kept_under(p.conn, [p.message("03-04 11:00", HI, out=True)]) == []


def test_a_chat_with_oneself_names_nobody():
    p = _phone()
    p.account(VERA + "@s.whatsapp.net", "WhatsApp", own=True)
    m = _kept(p, "WhatsApp", VERA + "@s.whatsapp.net")
    assert "is kept under" not in RecordSearch(p.conn).line(m)


def test_a_whatsapp_lid_is_no_phone_number():
    p = _phone()
    m = _kept(p, "WhatsApp", "220016465550122@lid", tie="noor")
    assert _shown(p, "QUILL wrote to ADEYEMI at 646-555-0122 on WhatsApp.", m)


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
    assert "'ADEYEMI' is not shown" in got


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


def test_a_refusal_names_the_same_record_each_time():
    """verify-bundle compares the stored reasons with a second run's, so none may hang on the
    order of a set."""
    p = _phone()
    a = p.call("03-04 10:00", way="incoming")
    blank = [p.call(f"03-04 1{h}:00", way="incoming", far=None) for h in range(1, 7)]
    s = used(p, "calls", after="2026-03-04", before="2026-03-04")
    got = p.refused(
        "ADEYEMI made seven calls on March 4, 2026.",
        part("ADEYEMI made", "shown", a),
        part("seven calls on March 4, 2026.", "shown", a, *blank, searches=[s]),
    )
    assert f"(such as {min(blank)}) name nobody on the other side" in got


def test_a_name_the_case_has_for_nobody_is_not_shown_as_the_sender():
    p = _phone()
    m = p.message("03-04 10:00", "its Marta, " + HI)
    assert "does not name 'Marta' as the sender" in _shown(p, "Marta texted QUILL.", m)
    got = _shown(p, "Someone giving the name Marta texted QUILL.", m)
    assert "no expert tied it" in got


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

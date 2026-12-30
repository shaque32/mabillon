"""Two people's equal words are two messages, not two copies of one (bug hunt find I39).

Two phones that wrote to each other each hold a message, so one quote found on both is one message
when the words are the same and the times at most two minutes apart. That was the whole rule. Two
people who each sent "on my way now" from their own phone, on two apps, to two other people, were
"read as copies of one message", and the second message vanished behind the first.

Records whose app, writer, or chat of two is known to differ are now two messages. A phone names
an account its own way, so only two ids of one form are ever said to be two accounts; what a file
does not say tells nothing apart (the last two groups are as two public practice phones, which
wrote to each other, hold their messages). Every name, number and message here is invented."""

import random
import re
import sqlite3
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from html import unescape
from itertools import combinations
from typing import NamedTuple

import pytest

from core.db import apply_schema, connect
from core.report.html import render_report
from core.report.selection import totals
from core.review import actions
from core.selection import audit as selection
from core.selection import parties
from core.selection.audit import lookup_note, selection_audit
from core.selection.picks import COPY_WINDOW, Facts, facts, same_message
from ui import around, talk

ALEX, DANA, KIM, LEE = "+12125550111", "+12125550122", "+12125550133", "+12125550144"
WORK = "+12125550155"  # a second phone of Alex's
UMA, MIA = "+12125550166", "+12125550177"
BRAZIL = "+5531912340002"
T = datetime(2026, 3, 10, 20, 0, tzinfo=UTC)


class Said(NamedTuple):
    """A message as one phone's file holds it."""

    file: str
    way: str
    by: str | None
    to: tuple[str, ...] = ()
    app: str = "SMS"
    at: int = 0  # seconds after T
    text: str = "on my way now"
    chat: str = "c"


def wa(number: str) -> str:
    return f"{number.removeprefix('+')}@s.whatsapp.net"


def out(by: str | None, *to: str, app: str = "SMS", file: str = "p1", **kw) -> Said:
    return Said(file, "outgoing", by, to, app, **kw)


def got(by: str | None, *to: str, app: str = "SMS", file: str = "p2", **kw) -> Said:
    return Said(file, "incoming", by, to, app, **kw)


def case(*said: Said, own: dict[str, list[tuple[str, str]]] | None = None) -> sqlite3.Connection:
    """A case of these messages, msg:0, msg:1 and so on. own: each phone's own accounts."""
    own = own if own is not None else {"p1": [("SMS", ALEX)], "p2": [("SMS", DANA)]}
    c = connect(":memory:")
    apply_schema(c)
    for f in ("p1", "p2", "p3"):
        c.execute(
            "INSERT INTO sources VALUES (?, 'synthetic', 'full_extraction', 'file_system', ?, ?,"
            " NULL, NULL, NULL, '2026-05-01T00:00:00Z')",
            (f, f"{f}.ufdr", f),
        )
        c.execute(
            "INSERT INTO devices VALUES (?, ?, 'x', 'phone', NULL, NULL, 'America/New_York')",
            (f"dev:{f}", f),
        )

    def account(file: str, app: str, ident: str) -> str:
        key = f"acc:{file}:{app}:{ident}"
        mine = f"dev:{file}" if (app, ident) in own.get(file, []) else None
        c.execute(
            "INSERT OR IGNORE INTO accounts VALUES (?, ?, 'x', ?, ?, ?, NULL)",
            (key, file, mine, app, ident),
        )
        return key

    for file, accounts in own.items():
        for app, ident in accounts:
            account(file, app, ident)
    for i, m in enumerate(said):
        thread = f"thr:{m.file}:{m.app}:{m.chat}"
        c.execute(
            "INSERT OR IGNORE INTO threads VALUES (?, ?, 'x', ?, ?, NULL)",
            (thread, m.file, f"dev:{m.file}", m.app),
        )
        c.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
            " ts_utc, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"msg:{i}", m.file, f"x!{i}", thread,
             None if m.by is None else account(m.file, m.app, m.by),
             m.way, f"{T + timedelta(seconds=m.at):%Y-%m-%dT%H:%M:%SZ}", m.text),
        )  # fmt: skip
        for to in m.to:
            c.execute(
                "INSERT INTO message_recipients VALUES (?, ?, NULL)",
                (f"msg:{i}", account(m.file, m.app, to)),
            )
    c.commit()  # a copy of a case with an open write waits for ever
    return c


def ids(said: Sequence[Said]) -> list[str]:
    return [f"msg:{i}" for i in range(len(said))]


def one(
    *said: Said,
    own: dict[str, list[tuple[str, str]]] | None = None,
    users: dict[str, str] | None = None,
) -> bool:
    """Whether the first two are read as copies of one message, whichever is asked first."""
    f = facts(used(case(*said, own=own), users or {}), ids(said))
    a, b = same_message(f["msg:0"], f["msg:1"]), same_message(f["msg:1"], f["msg:0"])
    assert a == b
    return a


def used(c: sqlite3.Connection, users: dict[str, str]) -> sqlite3.Connection:
    """The case once an expert has stated who used each phone, one person for one name."""
    people: dict[str, str] = {}
    for file, name in users.items():
        actions.stipulate_device_owner(
            c, f"dev:{file}", name, "expert:Test Expert", person_id=people.get(name)
        )
        people[name] = c.execute(
            "SELECT person_id FROM stipulations WHERE subject_id = ?", (f"dev:{file}",)
        ).fetchone()[0]
    return c


# ---------------------------------------------------------------- two messages


def test_two_people_who_each_sent_the_words_sent_two_messages() -> None:
    """The find: two phones, two senders, two receivers, two apps, both outgoing."""
    own = {"p1": [("SMS", ALEX)], "p2": [("WhatsApp", wa(KIM))]}
    other = out(wa(KIM), wa(LEE), app="WhatsApp", file="p2", at=70)
    assert not one(out(ALEX, DANA), other, own=own)


@pytest.mark.parametrize(
    ("a", "b", "own"),
    [
        # one app, two senders, whichever way the file writes a number
        (out(ALEX, KIM), out(DANA, KIM, file="p2"), None),
        (out(ALEX), out("(212) 555-0122", file="p2"), None),
        (out(ALEX), out("2125550122", app="Native Messages", file="p2"), {}),
        # the records name no sender: each was sent from its own phone, and the phones differ
        (out(None, app="WhatsApp"), out(None, app="WhatsApp", file="p2"), None),
        # user numbers and user names of one app
        (out("7001001", app="Telegram"), out("7001002", app="Telegram", file="p2"), {}),
        (got("7001001", app="Telegram", file="p1"), got("7001002", app="Telegram"), {}),
        (out("alex.s", app="Snapchat"), out("dana_k", app="Snapchat", file="p2"), {}),
        (out("Alex_S", app="Twitter"), got("Dana_K", app="Twitter"), {}),
        (out("alex99", app="Twitter"), got("dana_k", app="Twitter"), {}),
        (out("alexander_sokolov_photos", app="Instagram"), got("dana_k", app="Instagram"), {}),
        (out("alex", app="Instagram"), got("alex.s", app="Instagram"), {}),
        # the phone's own account by its number and by its user name
        (
            out(None, app="Telegram"),
            got("dana_k", app="Telegram"),
            {"p1": [("Telegram", ALEX), ("Telegram", "alex_s")]},
        ),
        # sent by one, and received from another
        (out(ALEX, DANA), got(KIM, DANA), None),
        (out(ALEX, DANA), got("212-555-0133"), None),
    ],
)
def test_another_sender_wrote_another_message(a: Said, b: Said, own) -> None:
    assert not one(a, b, own=own)


def test_two_phones_known_by_numbers_on_two_apps_sent_two_messages() -> None:
    own = {"p1": [("SMS", ALEX)], "p2": [("WhatsApp", wa(DANA))]}
    a, b = (out(None, app="Telegram", file=f) for f in ("p1", "p2"))
    assert not one(a, b, own=own)
    # a call log's own number stands under no app's name
    assert not one(a, b, own={"p1": [("SMS", ALEX)], "p2": [("unknown", "2125550122")]})
    # by their accounts on another app
    own = {"p1": [("Snapchat", "alex.s")], "p2": [("Snapchat", "dana_k")]}
    assert not one(a, b, own=own)
    assert one(a, b, own=own | {"p2": [("Snapchat", "alex.s")]})


@pytest.mark.parametrize(
    ("a", "b", "own"),
    [
        # Alex's phone holds the one to Kim, and Dana's the one to Dana
        (out(ALEX, KIM), got(ALEX, DANA), None),
        (out(None, KIM), got(ALEX, DANA), None),
        # Alex's file names no account of theirs, but Alex is who sent it
        (out(ALEX, KIM), got(ALEX, DANA), {"p2": [("SMS", DANA)]}),
        # a chat on WhatsApp, and the phones' own numbers stated for their texts alone
        (out(wa(ALEX), wa(KIM), app="WhatsApp"), got(wa(ALEX), wa(DANA), app="WhatsApp"), None),
        # two files of Alex's own phone
        (
            out(ALEX, KIM),
            out(ALEX, DANA, file="p2"),
            {"p1": [("SMS", ALEX)], "p2": [("SMS", ALEX)]},
        ),
        # it was sent to Kim, and Dana received one
        (
            out(None, "kim_l", app="Snapchat"),
            got("08d481bd-b007-4d47-9e9f-10fd38f3dd0e", app="Snapchat"),
            {"p2": [("Snapchat", "dana_k")]},
        ),
        # it was sent to a group Dana is not in
        (out(ALEX, KIM, LEE), got(ALEX, DANA), None),
        (out(ALEX, KIM, LEE), got(ALEX, DANA, UMA), None),
        (out(ALEX, KIM), got(ALEX, DANA, LEE), None),
    ],
)
def test_the_same_words_to_two_people_are_two_messages(a: Said, b: Said, own) -> None:
    """Within a minute: who a message sent from the phone went to, its file lists."""
    assert not one(a, b._replace(at=40), own=own)


@pytest.mark.parametrize(
    ("a", "b", "own"),
    [
        (got(ALEX, KIM, file="p1"), got(ALEX, DANA), {"p1": [("SMS", KIM)], "p2": [("SMS", DANA)]}),
        (
            got("alex.s", "kim_l", app="Snapchat", file="p1"),
            got("alex.s", "dana_k", app="Snapchat"),
            {"p1": [("Snapchat", "kim_l")], "p2": [("Snapchat", "dana_k")]},
        ),
    ],
)
def test_what_two_people_received_may_be_one_message_to_a_group(a: Said, b: Said, own) -> None:
    """A received message often lists only the phone's own user as who received it, in a group
    too. What the user wrote in that conversation lists who else is in it."""
    assert one(a, b, own=own)
    kim, app = a.to[0], a.app
    # Kim wrote back to Alex alone, so what Dana received is another message
    assert not one(a, b, out(kim, a.by, app=app, at=600, text="ok"), own=own)
    # Kim wrote back to Alex and Dana
    assert one(a, b, out(kim, a.by, b.to[0], app=app, at=600, text="ok"), own=own)


def test_who_received_messages_list_is_not_everyone_either() -> None:
    a, b = got(ALEX, KIM, LEE, file="p1"), got(ALEX, DANA)
    own = {"p1": [("SMS", KIM)], "p2": [("SMS", DANA)]}
    assert one(a, b, got(LEE, KIM, ALEX, file="p1", at=600, text="ok"), own=own)


@pytest.mark.parametrize("wrote", [((KIM,), (LEE,)), ((KIM,), ()), ((KIM, DANA), (LEE, UMA))])
def test_who_happened_to_answer_is_not_everyone_in_a_conversation(wrote) -> None:
    """Some tools list nobody as who a message went to (every chat app ALEAPP and iLEAPP read).
    Each phone's file then shows the members who wrote while that phone was in use."""
    said = tuple(
        got(wa(who), app="WhatsApp", file=f, at=600 + n, text=f"ok {n}")
        for f, them in zip(("p1", "p2"), wrote, strict=True)
        for n, who in enumerate(them)
    )
    # one account on two phones
    a, b = (out(wa(ALEX), app="WhatsApp", file=f) for f in ("p1", "p2"))
    assert one(a, b, *said, own={f: [("WhatsApp", wa(ALEX))] for f in ("p1", "p2")})
    # one person's two phones
    own = {"p1": [("WhatsApp", wa(ALEX))], "p2": [("WhatsApp", wa(WORK))]}
    users = {"p1": "Alex Stone", "p2": "Alex Stone"}
    assert one(a, out(wa(WORK), app="WhatsApp", file="p2"), *said, own=own, users=users)
    # two people's phones, and a third person's message
    a, b = (got(wa(MIA), app="WhatsApp", file=f) for f in ("p1", "p2"))
    assert one(a, b, *said, own=own)


@pytest.mark.parametrize(
    ("to", "more"),
    [
        # who wrote there is not among those listed: the list may be the group's own id, or old
        (("120363041234567890",), (got("7001044", app="Telegram", file="p1", at=600, text="ok"),)),
        (("7001044",), (got("7001055", app="Telegram", file="p1", at=600, text="ok"),)),
        (("7001044",), (Said("p1", "unknown", "7001055", app="Telegram", at=600, text="ok"),)),
        # one of them is known by a name alone, or by a number, which may be the other phone's user
        (("7001044", "Dana Kim"), ()),
        (("7001044", DANA), ()),
        # a message that names nobody may be a third person's
        (("7001044",), (got(None, app="Telegram", file="p1", at=600, text="ok"),)),
    ],
)
def test_a_list_that_may_leave_out_the_other_phones_user_tells_nothing_apart(to, more) -> None:
    own = {"p1": [("Telegram", "7001001")], "p2": [("Telegram", "7001002")]}
    a, b = out("7001001", *to, app="Telegram"), got("7001001", "7001002", app="Telegram")
    assert one(a, b, *more, own=own)
    assert not one(out("7001001", "7001044", app="Telegram"), b, own=own)


def test_who_joined_later_is_in_the_conversation() -> None:
    """Dana wrote to Kim before Alex joined them, so what Dana sent lists Kim alone. What Kim wrote
    since lists both."""
    before = out(DANA, KIM, file="p2", at=-86400, text="hi")
    for way in ("incoming", "unknown"):
        a, b = got(KIM, ALEX, DANA, file="p1"), Said("p2", way, KIM, (DANA, ALEX))
        assert one(a, b, before)
    # with no such list Dana and Kim are all there is
    assert not one(got(KIM, ALEX, file="p1"), got(KIM, DANA), before)
    assert not one(got(KIM, ALEX, file="p1"), got(KIM, DANA, LEE), before)


@pytest.mark.parametrize("name", ["alex@icloud.com", "Alex Stone"])
def test_an_account_its_file_says_is_the_phones_own_is_not_somebody_else(name: str) -> None:
    """An iPhone's user gets some messages at an email address, and a file may give the user by
    name: no id that two files are compared by, but the file says whose it is."""
    a, b = out(ALEX, KIM, app="iMessage"), got(ALEX, DANA, app="iMessage")
    answer = got(KIM, name, app="iMessage", file="p1", at=600, text="ok")
    own = {"p1": [("iMessage", ALEX), ("iMessage", name)], "p2": [("iMessage", DANA)]}
    assert not one(a, b, answer, own=own)
    # where the file does not say so, it may be somebody who joined later
    assert one(a, b, answer, own=own | {"p1": [("iMessage", ALEX)]})
    # Dana's phone got its message there: it is still Dana's, and Alex wrote to Kim alone
    own = {"p1": [("iMessage", ALEX)], "p2": [("iMessage", DANA), ("iMessage", name)]}
    assert not one(a, got(ALEX, name, app="iMessage"), own=own)


def test_who_wrote_back_may_be_listed_in_another_form() -> None:
    back = got("(212) 555-0133", file="p1", at=600, text="ok")
    assert not one(out(ALEX, KIM), got(ALEX, DANA), back)


def test_a_phone_may_have_a_second_number_its_file_does_not_name_as_its_own() -> None:
    second = "+12125550199"
    assert one(out(ALEX, second), got(ALEX, second))
    assert not one(out(ALEX, second), got(ALEX, DANA))


def test_two_groups_whose_members_are_named_two_ways_may_be_one() -> None:
    own = {"p1": [("Telegram", "7001001")], "p2": [("Telegram", "7001001")]}
    here = out("7001001", KIM, "7001044", app="Telegram")
    there = out("7001001", "7001055", "7001066", app="Telegram", file="p2")
    assert one(here, there, own=own)
    assert not one(out("7001001", "7001044", app="Telegram"), there, own=own)


@pytest.mark.parametrize(
    ("a", "b"),
    [("WhatsApp", "Signal"), ("SMS", "Instagram"), ("Native Messages", "WhatsApp")],
)
def test_the_same_words_on_two_apps_are_two_messages(a: str, b: str) -> None:
    assert not one(out(None, app=a), got(None, app=b), own={})


# ---------------------------------------------------------------- one message, seen twice


@pytest.mark.parametrize(
    ("a", "b", "own"),
    [
        # the two ends of a chat
        (out(ALEX, DANA), got(ALEX, DANA), None),
        (out(ALEX, DANA), got("(212) 555-0111", app="Native Messages"), None),
        (out(wa(ALEX), wa(DANA), app="WhatsApp"), got(ALEX, app="WhatsApp"), None),
        (out(None, app="Telegram"), got("7001001", app="Telegram"), {}),
        # a number written the national way at one end
        (out("+447911123456"), got("07911 123456"), {"p1": [("SMS", "+447911123456")]}),
        # one file writes a "+" before it, the other a WhatsApp id
        (
            out(BRAZIL, app="WhatsApp"),
            got(wa(BRAZIL), app="WhatsApp"),
            {"p1": [("WhatsApp", BRAZIL)]},
        ),
        # an id that is no phone's number
        (out("0000000000", DANA), got("0000000000"), {"p1": [("SMS", "0000000000")]}),
        # a phone with two numbers, whose file names the first as the sender
        (out(ALEX), got(LEE), {"p1": [("SMS", ALEX), ("Phone", LEE)], "p2": [("SMS", DANA)]}),
        # one app under two names, or under none
        (out(None, app="Messenger"), got(None, app="Facebook Messenger"), {}),
        (out(None, app="SMS"), got(None, app="Messages"), {}),
        (out(None, app="Telegram"), got(None, app="unknown"), {}),
        # the phone's accounts on other apps say nothing of this one
        *(
            (out(None, app=app), got("alex.s", app="Snapchat"), {"p1": [("Instagram", "sokolov")]})
            for app in ("Snapchat", "unknown")
        ),
    ],
)
def test_the_two_ends_of_a_chat_hold_one_message(a: Said, b: Said, own) -> None:
    assert one(a, b, own=own)


CODE = "08d481bd-b007-4d47-9e9f-10fd38f3dd0e"


@pytest.mark.parametrize(
    ("app", "mine", "theirs"),
    [
        # as the two public practice phones hold their Snapchat messages: a code on the sender's
        # own phone, a user name on the other
        ("Snapchat", CODE, "alex.s"),
        ("Snapchat", CODE.replace("-", ""), "alex.s"),
        ("Telegram", "7001001", "alex_s"),
        ("Skype", "alex@example.com", "alex.s"),
        # one name, in other letters or with the sign put before it
        ("Twitter", "Alex_S", "alex_s"),
        ("Telegram", "@alex_s", "alex_s"),
        # a person's name is no account's id, nor is none
        *(("Threema", name, "alex.s") for name in ("Alex Sokolov", "Alex", "ALEX", "алекс", "")),
        # one person has a number and several addresses for a phone's own messages
        ("SMS", ALEX, "alex@example.com"),
        ("SMS", "sokolov@example.com", "alex@example.com"),
    ],
)
def test_one_account_named_in_two_forms_is_not_two_senders(
    app: str, mine: str, theirs: str
) -> None:
    own = {"p1": [(app, mine), ("Phone", ALEX)], "p2": [("Phone", DANA)]}
    assert one(out(mine, app=app), got(theirs, app=app), own=own)
    assert one(got(mine, app=app, file="p1"), got(theirs, app=app), own={})


@pytest.mark.parametrize(
    ("mine", "theirs", "at_home"),
    [
        ("+12125550111", "+12125550122", "(212) 555-0122"),
        ("+525512340001", "+525512340002", "55 1234 0002"),  # Mexico
        ("+79161230001", "+79161230002", "8 916 123-00-02"),  # Russia
        ("+919812340001", "+919812340002", "98123 40002"),  # India
        ("+393331230001", "+393331230002", "333 123 0002"),  # Italy
        ("+33612340001", "+33612340002", "06 12 34 00 02"),  # France
        ("+61412340001", "+61412340002", "0412 340 002"),  # Australia
        ("+31612340001", "+31612340002", "06 12340002"),  # the Netherlands
        ("+447911120001", "+447911120002", "07911 120002"),  # Britain
        ("+4915112340001", "+4915112340002", "0151 12340002"),  # Germany
        ("+5491123450001", "+5491123450002", "011 15 2345-0002"),  # Argentina
        ("+6591230001", "+6591230002", "9123 0002"),  # Singapore
    ],
)
def test_a_number_as_it_is_dialled_at_home_is_that_number(mine, theirs, at_home) -> None:
    own = {"p1": [("SMS", mine)], "p2": [("SMS", theirs)]}
    assert one(out(mine, at_home), got(mine, theirs), own=own)
    assert one(got(at_home, mine, file="p1"), out(theirs, mine, file="p2"), own=own)
    # the last digit is another person's number
    another = at_home[:-1] + "7"
    assert not one(out(mine, another), got(mine, theirs), own=own)
    assert not one(got(another, mine, file="p1"), out(theirs, mine, file="p2"), own=own)


def test_a_user_name_written_with_its_sign_is_a_user_name() -> None:
    a, b = out("@alex_s", app="Telegram"), out("dana_k", app="Telegram", file="p2")
    assert not one(a, b, own={})
    assert one(a, out("alex@example.com", app="Telegram", file="p2"), own={})


def test_a_user_name_of_no_letters_is_a_name_like_any_other() -> None:
    assert one(out("\u2665", app="Instagram"), got("\u2665", app="Instagram"), own={})
    assert not one(out("\u2665", app="Instagram"), got("alex.s", app="Instagram"), own={})


@pytest.mark.parametrize(
    ("app", "short", "long", "another"),
    [
        ("Instagram", "alex.s", "instagram.com/alex.s", "instagram.com/dana_k"),
        ("Instagram", "alex.s", "https://www.instagram.com/alex.s/?hl=en", "dana_k"),
        ("Telegram", "alex_s", "https://t.me/alex_s", "https://t.me/dana_k"),
        ("Skype", "live:alex.s", "8:live:alex.s", "8:live:dana.k"),
        ("Skype", "live:.cid.08d481bdb0074d47", "8:live:.cid.08d481bdb0074d47",
         "live:.cid.77d481bdb0074d47"),
        ("Discord", "alex.s", "alex.s#4417", "dana.k#4417"),
        ("Skype", "alex@example.com", "mailto:alex@example.com", "alex@example.org"),
    ],
)  # fmt: skip
def test_an_account_written_as_a_link_is_that_account(app, short, long, another) -> None:
    for a, b in ((short, long), (long, short)):
        assert one(out(a, app=app), got(b, app=app), own={})
        assert not one(out(another, app=app), got(b, app=app), own={})


def test_a_bare_number_under_no_app_may_be_a_number_or_a_user_number() -> None:
    assert one(out("7001001555", app="unknown"), got(ALEX, app="Telegram"), own={})


def test_one_phone_in_two_files_and_one_person_on_two_phones_hold_one_message() -> None:
    own = {"p1": [("SMS", ALEX)], "p2": [("Native Messages", "2125550111")]}
    assert one(out(ALEX, KIM), out("2125550111", KIM, app="Native Messages", file="p2"), own=own)
    assert one(out(None, KIM), out(None, app="Native Messages", file="p2"), own=own)
    # one account on two phones of two numbers
    own = {"p1": [("SMS", ALEX), ("Telegram", "7001001")],
           "p2": [("SMS", DANA), ("Telegram", "7001001")]}  # fmt: skip
    for by, to in (("7001001", ()), (None, ("7001009",))):
        a, b = (out(by, *to, app="Telegram", file=f) for f in ("p1", "p2"))
        assert one(a, b, own=own)
    # one person's accounts on two apps
    own = {"p1": [("Instagram", "sokolov")], "p2": [("Snapchat", "alex.s")]}
    assert one(out(None), out(None, file="p2"), own=own)
    # nothing is known of either phone
    assert one(out(None), out(None, file="p2"), own={})


TWO_PHONES = {"p1": [("Native Messages", ALEX)], "p2": [("Native Messages", WORK)]}


def _texts(way, *who: tuple[str, ...]) -> tuple[Said, ...]:
    return tuple(
        way(by, *to, app="Native Messages", file=f)
        for f, (by, *to) in zip(("p1", "p2"), who, strict=True)
    )


# a message sent once, kept in step on two phones, each file naming the phone's own number
IN_STEP = _texts(out, (ALEX, KIM), (WORK, KIM))


@pytest.mark.parametrize(
    ("said", "own"),
    [
        (IN_STEP, TWO_PHONES),
        (tuple(m._replace(way="unknown") for m in IN_STEP), TWO_PHONES),
        # an app whose file names neither the phone's own account nor who sent it
        (tuple(out(None, "7001044", app="Telegram", file=f) for f in ("p1", "p2")),
         {"p1": [("SMS", ALEX)], "p2": [("SMS", WORK)]}),
    ],
    ids=["sent", "no direction", "no account"],
)  # fmt: skip
def test_one_persons_two_phones_hold_one_message(said, own) -> None:
    """Two numbers are two people's until an expert states that one person used both phones."""
    assert not one(*said, own=own)
    assert not one(*said, own=own, users={"p1": "Alex Stone"})
    assert not one(*said, own=own, users={"p1": "Alex Stone", "p2": "Dana Reed"})
    assert one(*said, own=own, users={"p1": "Alex Stone", "p2": "Alex Stone"})


def test_what_one_person_received_on_two_phones_may_be_one_message() -> None:
    said = _texts(got, (KIM, ALEX), (KIM, WORK))
    # from the first phone they wrote back to Kim alone
    back = out(ALEX, KIM, app="Native Messages", at=600, text="ok")
    assert not one(*said, back, own=TWO_PHONES)
    assert one(*said, back, own=TWO_PHONES, users={"p1": "Alex Stone", "p2": "Alex Stone"})


def test_a_message_of_the_phones_own_account_was_sent_whatever_its_direction_says() -> None:
    own = {"p1": [("WhatsApp", wa(ALEX))], "p2": [("WhatsApp", wa(ALEX))]}
    b = out(wa(ALEX), wa(KIM), app="WhatsApp", file="p2")
    for way in ("outgoing", "incoming", "unknown"):
        assert one(Said("p1", way, wa(ALEX), app="WhatsApp"), b, own=own)


def _on_both(*to: tuple[str, ...], more: tuple[Said, ...] = ()) -> bool:
    """Whether what one person sent from each of their two phones is read as one message."""
    said = _texts(out, *((by, *who) for by, who in zip((ALEX, WORK), to, strict=True)))
    return one(*said, *more, own=TWO_PHONES, users={"p1": "Alex Stone", "p2": "Alex Stone"})


def test_one_person_who_wrote_to_two_people_sent_two_messages() -> None:
    assert not _on_both((KIM,), (LEE,))
    # one account on two phones: that Alex is in both chats, as what they answered lists, is no news
    own = {f: [("SMS", ALEX)] for f in ("p1", "p2")}
    said = [out(ALEX, KIM), out(ALEX, LEE, file="p2")]
    said += [got(m.to[0], ALEX, file=m.file, at=600, text="ok") for m in said]
    assert not one(*said, own=own)


def test_one_person_who_wrote_to_one_and_to_a_group_sent_two_messages() -> None:
    assert not _on_both((KIM,), (LEE, DANA))
    assert not _on_both((KIM, UMA), (LEE, DANA))
    # a group kept in step, whether or not each phone names everyone in it
    assert _on_both((LEE, DANA), (LEE, DANA))
    assert _on_both((LEE,), (LEE, DANA))
    assert _on_both(("22395",), ("22395",))  # a service
    # one of them in both, as each phone writes the number
    assert _on_both((KIM, "07911 123456"), ("+447911123456", LEE))
    # who is known by a name alone may be anyone, and so may who wrote with no name at all
    assert _on_both(("Kim",), (LEE, DANA))
    nobody = got(None, app="Native Messages", file="p1", at=600, text="ok")
    assert _on_both((KIM,), (LEE, DANA), more=(nobody,))


@pytest.mark.parametrize(
    ("app", "member"),
    [
        ("WhatsApp", "4477{}0{:05}@s.whatsapp.net"),
        ("Telegram", "https://t.me/user_{}_{}"),
        ("Google Chat", "user_{}_{}@example.com"),
        ("Teams", "8:orgid:{:08}-596f-4d39-b557-{:012}"),
    ],
)
def test_large_groups_are_not_compared_person_by_person(monkeypatch, app, member) -> None:
    """The same words to three groups of 300, from one account on two phones, each file with who is
    in them. Two hundred thousand pairs of people would take seconds, also where all their ids
    share a part."""
    own = {f: [(app, member.format(9, 9))] for f in ("p1", "p2")}
    said = [
        out(None, *(member.format(group, i) for i in range(300)), app=app, file=f, at=group,
            chat=f"g{group}")
        for f in ("p1", "p2") for group in (1, 2, 3)
    ]  # fmt: skip
    f = facts(case(*said, own=own), ids(said))
    compared = []
    is_one = parties._one
    monkeypatch.setattr(parties, "_one", lambda a, b: compared.append(a) or is_one(a, b))
    copies = [(a, b) for a, b in combinations(f, 2) if same_message(f[a], f[b])]
    assert copies == [("msg:0", "msg:3"), ("msg:1", "msg:4"), ("msg:2", "msg:5")]
    assert len(compared) < 5000, len(compared)


def test_looking_somebody_up_finds_whom_comparing_each_person_would() -> None:
    rng = random.Random(1)  # noqa: S311 - a seeded sample, not a secret
    words = ("t.me", "alex_s", "al", "example.com", "8", "orgid", "alex", "user")
    starts = ("1919555", "1212555", "44770090", "5531912", "553191")

    def account() -> parties.Id | None:
        if rng.random() < 0.5:
            return parties._id("Telegram", "/".join(rng.choices(words, k=rng.randint(1, 4))))
        n = f"{rng.choice(starts)}{rng.randint(0, 40):04}"
        return parties._id("SMS", rng.choice((f"+{n}", f"0{n[-9:]}", n[-7:], wa(n))))

    found = 0
    for _ in range(300):
        people, asked = ([i for i in (account() for _ in range(15)) if i] for _ in range(2))
        is_in = parties._in(frozenset(people))
        for i in asked:
            assert is_in(i) == any(parties._one(i, x) for x in people), (i, people)
            found += is_in(i)
    assert found > 500, found


def test_a_group_message_is_one_message_on_every_phone_it_reached() -> None:
    """Some tools list only the phone's own user as who received a group's message."""
    own = {"p1": [("SMS", KIM)], "p2": [("SMS", DANA)]}
    a, b = got(ALEX, KIM, file="p1"), got(ALEX, DANA)
    # someone else wrote there too, so it is not a chat of two
    others = [got(LEE, to, file=f, at=600, text="ok") for f, to in (("p1", KIM), ("p2", DANA))]
    assert one(a, b, *others, own=own)
    assert not one(got(DANA, KIM, file="p1"), b, *others, own=own)
    # a message that names nobody may be a third person's
    assert one(out(ALEX, KIM), b, got(None, file="p1", at=600, text="ok"))


def test_records_whose_people_were_not_read_are_compared_by_words_and_time() -> None:
    """As the gaps page compares the calls two files hold."""
    a, b = (Facts(f"call:{f}", "t", f, frozenset({"Outgoing call"}), T) for f in ("p1", "p2"))
    assert same_message(a, b)


# ---------------------------------------------------------------- what rests on the rule

KIMS = {"p1": [("SMS", ALEX)], "p2": [("WhatsApp", wa(KIM))]}


def two_people(**kw) -> tuple[Said, Said]:
    """The find: Alex tells Dana by text, and Kim tells Lee on WhatsApp 70 seconds later."""
    return out(ALEX, DANA, **kw), out(wa(KIM), wa(LEE), app="WhatsApp", file="p2", at=70, **kw)


def quoted(c: sqlite3.Connection, words: str = "on my way now") -> sqlite3.Connection:
    """The case with a document whose only paragraph quotes these words."""
    text = f'1. Agents found a message reading "{words}".'
    c.execute(
        "INSERT INTO sources VALUES ('doc', 'govdoc', 'unknown', 'not_applicable', 'doc.pdf',"
        " 'd', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    c.execute("INSERT INTO govdocs VALUES ('g', 'doc', 'AFFIDAVIT (SYNTHETIC)', 'affidavit')")
    c.execute(
        "INSERT INTO govdoc_paragraphs VALUES ('para:g:1:1', 'g', 1, 1, '1', 0, ?, ?, 0)",
        (len(text), text),
    )
    c.commit()
    return c


def test_a_quote_two_people_wrote_is_not_placed_as_one_message() -> None:
    c = quoted(case(*two_people(), own=KIMS))
    (unit,) = selection_audit(c).units
    (lk,) = unit.lookups
    assert lk.hits == ("msg:0", "msg:1") and lk.places == () and unit.passages == ()
    assert lookup_note(lk) == (
        "Found in 2 messages. Code cannot confirm they are one message seen on different phones, "
        "so it does not decide which one is meant. Not placed."
    )
    report = " ".join(unescape(re.sub(r"<[^>]+>", " ", render_report(c))).split())
    assert "Code cannot confirm they are one message seen on different phones" in report
    assert "copies of one message" not in report


def test_a_quote_on_one_persons_two_phones_is_placed_once_they_are_stated(tmp_path) -> None:
    """The quotes' index is kept in memory while the messages stay the same, and an expert's
    statement can change."""
    c = sqlite3.connect(tmp_path / "case.db")
    quoted(case(*IN_STEP, own=TWO_PHONES)).backup(c)

    def placed() -> int:
        ((lk,),) = (u.lookups for u in selection_audit(c).units)
        return len(lk.places)

    assert placed() == 0
    used(c, {"p1": "Alex Stone", "p2": "Alex Stone"})
    c.commit()
    assert placed() == 2
    actions.withdraw_stipulation(c, "stip:device_owner:dev:p2", "expert:Test Expert")
    c.commit()
    assert placed() == 0
    c.close()


def test_a_quote_in_a_group_kept_on_two_phones_is_placed_once() -> None:
    """The file of a chat app often lists nobody as who a message went to. Kim answered while one
    phone was in use, and Lee while the other was."""
    me = [("WhatsApp", wa(ALEX))]
    c = quoted(
        case(
            out(wa(ALEX), app="WhatsApp"),
            out(wa(ALEX), app="WhatsApp", file="p2", at=1),
            got(wa(KIM), app="WhatsApp", file="p1", at=300, text="ok then"),
            got(wa(LEE), app="WhatsApp", at=400, text="fine by me"),
            own={"p1": me, "p2": me},
        )
    )
    audit = selection_audit(c)
    ((lk,),) = (u.lookups for u in audit.units)
    assert len(lk.places) == 2 and lookup_note(lk) == (
        "Found in 2 messages with the same text, on 2 sources and at most 2 minutes apart, "
        "so read as copies of one message."
    )
    assert totals(audit.units, audit.same).picked == 1


def test_two_peoples_messages_an_examiner_tagged_are_two_exchanges() -> None:
    c = case(*two_people(), own=KIMS)
    c.execute("UPDATE messages SET bookmarked = 1")
    c.commit()
    audit = selection_audit(c)
    (unit,) = audit.units
    assert [(p.picked_ids, p.copy_of) for p in unit.passages] == [
        (("msg:0",), None),
        (("msg:1",), None),
    ]
    assert audit.same == {}
    got = totals(audit.units, audit.same)
    assert (got.picked, got.exchanges) == (2, 2)


def test_a_group_of_copies_holds_no_two_messages_known_to_be_two() -> None:
    """The file of the second phone does not say who wrote it, so it may be a copy of either of
    the others; those two were written by two people, so all three are never one."""
    own = {"p1": [("SMS", ALEX)], "p2": [("SMS", DANA)], "p3": [("SMS", KIM)]}
    c = case(
        out(ALEX, DANA, KIM, text="ok"),
        got(None, text="ok", at=20),
        got(LEE, KIM, file="p3", text="ok", at=40),
        got(DANA, KIM, file="p3", text="hello", at=300),
        own=own,
    )
    c.execute("UPDATE messages SET bookmarked = 1 WHERE body = 'ok'")
    c.commit()
    audit = selection_audit(c)
    stands_for = [audit.same.get(m, m) for m in ("msg:0", "msg:1", "msg:2")]
    assert stands_for[0] == stands_for[1] != stands_for[2]
    assert totals(audit.units, audit.same).picked == 2


def test_a_group_of_copies_holds_no_two_messages_of_one_phone() -> None:
    """Alex sends "ok" twice, and Dana's file holds one of the two."""
    c = case(
        *(out(ALEX, DANA, text="ok", at=s) for s in (0, 40)), got(ALEX, DANA, text="ok", at=20)
    )
    c.execute("UPDATE messages SET bookmarked = 1")
    c.commit()
    audit = selection_audit(c)
    assert audit.same == {"msg:2": "msg:0"}
    assert totals(audit.units, audit.same).picked == 2


def most_pairs(here: list, there: list) -> int:
    """The most copies two lists can hold, each record used once: every pairing tried."""
    if not here:
        return 0
    best = most_pairs(here[1:], there)
    for k, other in enumerate(there):
        if same_message(here[0], other):
            best = max(best, 1 + most_pairs(here[1:], there[:k] + there[k + 1 :]))
    return best


def test_what_each_phone_lacks_is_counted_from_the_best_pairing() -> None:
    """Both people write "ok" within seconds, and some records do not say who wrote them, so the
    nearest message still free is not always the right one to pair with."""
    # the first record may be a copy of either; the second of the first alone
    ends = {"p1": [("SMS", ALEX)], "p2": [("SMS", DANA)]}
    said = (
        Said("p1", "unknown", None, text="ok"),
        out(ALEX, text="ok", at=10),
        got(ALEX, text="ok"),
        out(DANA, file="p2", text="ok", at=10),
    )
    f = facts(case(*said, own=ends), ids(said))
    assert selection.not_copied([f["msg:0"], f["msg:1"]], [f["msg:2"], f["msg:3"]]) == (0, 0)

    rng = random.Random(20261230)  # noqa: S311 - a seeded sample, not a secret
    seen = {"left": 0, "nobody": 0, "two senders": 0}
    for _ in range(300):
        said = []
        for file, me, them in (("p1", ALEX, DANA), ("p2", DANA, ALEX)):
            for _ in range(rng.randint(1, 5)):
                way = rng.choice(("outgoing", "incoming", "unknown"))
                by = None if rng.random() < 0.3 else {"outgoing": me}.get(way, them)
                at, text = rng.choice((0, 5, 60, 130, 200)), rng.choice(("ok", "ok", ""))
                said.append(Said(file, way, by, at=at, text=text))
        f = facts(case(*said, own=ends), ids(said))
        here, there = ([x for x in f.values() if x.source_id == s] for s in ("p1", "p2"))
        n = most_pairs(here, there)
        assert selection.not_copied(here, there) == (len(here) - n, len(there) - n), said
        seen["left"] += n < min(len(here), len(there))
        seen["nobody"] += any(m.by is None for m in said)
        seen["two senders"] += any(
            a.texts == b.texts and abs(a.utc - b.utc) <= COPY_WINDOW and not same_message(a, b)
            for a in here
            for b in there
        )
    assert min(seen.values()) > 100, seen


def test_a_time_at_either_end_of_the_calendar_is_compared_like_any_other() -> None:
    """A clock never set can write the year 1, and a broken record the year 9999."""
    said = out(ALEX), got(ALEX), got(ALEX)
    a, b, c = facts(case(*said), ids(said)).values()
    second = timedelta(seconds=1)
    for end, beside in ((datetime.min, second), (datetime.max, -second)):
        at = end.replace(tzinfo=UTC)
        here, there = [replace(a, utc=at)], [replace(b, utc=at), replace(c, utc=at + beside)]
        assert selection.not_copied(here, there) == (0, 1)
        assert selection.not_copied(there, here) == (1, 0)


def test_a_conversation_with_somebody_else_is_no_copy_of_this_one() -> None:
    """Alex sends Dana and Kim one text each, in the same words. From a group they are all in,
    Dana's own copy of theirs is not a copy of the conversation with Kim."""
    own = {"p1": [("SMS", ALEX)], "p2": [("SMS", DANA)]}
    c = case(
        out(ALEX, DANA, KIM, text="hello all", chat="all"),
        out(ALEX, KIM, chat="kim"),
        got(ALEX, DANA, chat="alex", at=20),
        own=own,
    )
    each = around.kin(talk.Files(c).talk("msg:0"), T, T + timedelta(minutes=5))
    assert {(k.talk.info.id, k.copy) for k in each} == {
        ("thr:p1:SMS:kim", False),
        ("thr:p2:SMS:alex", False),
    }
    # the conversation with Dana is held on both phones
    c = case(
        out(ALEX, DANA, KIM, text="hello all", chat="all"),
        out(ALEX, DANA, chat="dana"),
        got(ALEX, DANA, chat="alex", at=20),
        own=own,
    )
    each = around.kin(talk.Files(c).talk("msg:0"), T, T + timedelta(minutes=5))
    assert {(k.talk.info.id, k.copy) for k in each} == {
        ("thr:p1:SMS:dana", False),
        ("thr:p2:SMS:alex", True),
    }

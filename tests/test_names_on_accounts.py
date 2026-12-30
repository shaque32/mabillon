"""Which name the phones' records put on an account (core/identity/links.py), and what People and
accounts asks from it: a chat with no name of its own is titled with its list of participants,
which names nobody, and a saved contact holds an account's number however either is written.
Every name, number and message here is made up."""

from __future__ import annotations

import html
import re
import sqlite3
from pathlib import Path

import pytest

from core.db import apply_schema
from core.identity import links as L
from core.ingest.cellebrite_excel import CellebriteExcelImporter
from core.ingest.ufdr import UfdrImporter
from core.review import account_names, actions
from eval.synthetic.ufdr import field, many, model, one, party, report_xml, ts_field, write_package
from tests.conftest import write_xlsx
from ui.app import App, Request

EXPERT = "expert:Test Expert"
OWN = "+12125550100"
ALEX = "+19195550102"
type Who = tuple[str | None, str | None, bool | None]
ME: Who = (OWN, "Daniel Petrov", True)


@pytest.fixture
def case(tmp_path) -> Path:
    path = tmp_path / "case.db"
    with sqlite3.connect(path) as conn:
        apply_schema(conn)
    return path


@pytest.fixture
def conn(case):
    c = sqlite3.connect(case)
    c.execute("PRAGMA foreign_keys = ON")
    yield c
    c.close()


def _chat(app: str, key: str, me: Who, other: Who, name: str | None = None) -> str:
    message = model(
        "InstantMessage",
        field("Source", app),
        one("From", party(*other)),
        many("To", [party(*me)]),
        field("Body", f"see you there {key}"),
        ts_field("TimeStamp", "2026-03-10T15:00:00.000-05:00"),
    )
    return model(
        "Chat",
        field("Source", app),
        field("Id", key),
        field("Name", name),
        many("Participants", [party(*me), party(*other)]),
        many("Messages", [message], "InstantMessage"),
    )


def _contact(name: str, entry: str) -> str:
    saved = model("PhoneNumber", field("Category", "Mobile"), field("Value", entry))
    return model("Contact", field("Name", name), many("Entries", [saved], "ContactEntry"))


def _phone(
    conn: sqlite3.Connection, path: Path, source: str = "item1", **models: list[str]
) -> None:
    meta = [
        ("Device Name", "Phone"),
        ("Model", "Galaxy S22"),
        ("Time zone", "(UTC-05:00) New York"),
    ]
    write_package(path / f"{source}.ufdr", report_xml(models, meta))
    UfdrImporter(source_id=source).import_source(path / f"{source}.ufdr", conn)
    conn.commit()


def _excel(conn: sqlite3.Connection, path: Path, participants: str, **more: str) -> None:
    head = ["#", "Chat #", "Source", "Participants", "From", "To", "Body", "Timestamp: Time"]
    row = [1, 1, "WhatsApp", participants, ALEX, f"{OWN} (owner)", "hello", "2026-03-13 13:30:00"]
    head[3:3], row[3:3] = list(more), list(more.values())
    summary = [["Extraction type", "Logical"], ["Device", "Pixel 7"], ["Device time zone", "UTC"]]
    write_xlsx(path / "item1.xlsx", {"Summary": summary, "Chats": [head, row]})
    CellebriteExcelImporter(source_id="item1").import_source(path / "item1.xlsx", conn)
    conn.commit()


def _names(conn: sqlite3.Connection, identifier: str) -> dict[str, list[str]]:
    """Kind -> the names the records put on the accounts of this identifier."""
    out: dict[str, list[str]] = {}
    for g in L.load(conn).groups.values():
        if g.identifier == identifier:
            for s in g.names:
                out.setdefault(s.kind, []).append(s.text)
    return out


def _proposed(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    L.propose_links(conn)
    conn.commit()
    return conn.execute(
        "SELECT a.identifier, p.name FROM identity_links l JOIN accounts a ON a.id = l.account_id"
        " JOIN persons p ON p.id = l.person_id WHERE l.status = 'proposed' ORDER BY 1, 2"
    ).fetchall()


def _people(case: Path) -> str:
    """People and accounts as its reader sees it."""
    app = App(case, expert="Test Expert", port=8765)
    r = app.handle(Request("GET", "/identities", {}, {"host": "127.0.0.1:8765"}))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", r.text)).split())


# ---------------------------------------------------------------- a chat with no name of its own


def test_a_phones_user_is_not_asked_about_everybody_they_wrote_to(conn, case, tmp_path):
    """Each chat's title is then the list of who is in it, the phone's user among them."""
    others: list[Who] = [
        ("+19195550100", "Kim", False),
        ("+19195550101", "Lee", False),
        (ALEX, None, False),
        ("u085311ecd9e", "Mom", False),  # an id no list of people is split by
    ]
    _phone(conn, tmp_path, Chat=[_chat("WhatsApp", f"c{i}", ME, o) for i, o in enumerate(others)])
    titles = [t for (t,) in conn.execute("SELECT title FROM threads ORDER BY id")]
    assert all("Daniel Petrov" in t and "\n" in t for t in titles) and len(titles) == 4
    actions.stipulate_device_owner(conn, "dev:item1", "Daniel Petrov", EXPERT)
    assert _proposed(conn) == []
    page = _people(case)
    assert "Did Daniel Petrov use" not in page and "It holds the full name" not in page
    assert "conversation title" not in page.replace("one-to-one conversation titles", "")
    # what the list says of the other side stands on the account itself
    assert _names(conn, "+19195550100") == {"account name": ["Kim"]}
    actions.add_person(conn, "KIM", EXPERT)
    assert _proposed(conn) == [("+19195550100", "KIM")]


@pytest.mark.parametrize(
    "participants",
    [
        f"{OWN} Daniel Petrov (owner)\n{ALEX} Kim",
        f"{ALEX} Kim; {OWN} Daniel Petrov (owner)",
        f"{ALEX} Kim, {OWN} Daniel Petrov (owner)",
        f"{ALEX} Kim, {OWN} Daniel Petrov",  # not marked: the number is this phone's own
        "Kim\nDaniel Petrov (owner)",
        "Kim\nDaniel Petrov",
        f"{OWN} Daniel Petrov (owner)",
        f"{OWN} Daniel Petrov",
    ],
)
def test_a_list_of_participants_is_nobodys_name(conn, tmp_path, participants):
    _excel(conn, tmp_path, participants)
    assert conn.execute("SELECT title FROM threads").fetchall() == [(participants,)]
    actions.stipulate_device_owner(conn, "dev:item1", "Daniel Petrov", EXPERT)
    assert _proposed(conn) == []
    assert "thread title" not in _names(conn, ALEX)


@pytest.mark.parametrize(
    "title", ["Kim", "Kim, Lee", "Lee; Kim", "Kim (work)", f"{ALEX} Kim", "Kim 2", "+1 Kim"]
)
def test_a_chats_own_name_still_names_the_other_side(conn, tmp_path, title):
    more = {"Name": title}
    _excel(conn, tmp_path, f"{OWN} Daniel Petrov (owner)\n{ALEX}", **more)
    assert conn.execute("SELECT title FROM threads").fetchall() == [(title,)]
    actions.add_person(conn, "KIM", EXPERT)
    assert _names(conn, ALEX)["thread title"] == [title]
    assert _proposed(conn) == [(ALEX, "KIM")]


TIKTOK = ("6787436503258760198", "6874298119962887173")  # the phone's user, and the other one


@pytest.mark.parametrize(
    "title",
    [
        f"0:1:{TIKTOK[0]}:{TIKTOK[1]}",  # as TikTok writes it: the two user ids joined
        f"{TIKTOK[1]}_{TIKTOK[0]}",
        "340282366841710301244258692348146751210",  # as Instagram does: a number of its own
    ],
)
def test_an_id_the_app_gave_a_chat_is_nobodys_name(conn, case, tmp_path, title):
    me, kim = ((who, None, own) for who, own in zip(TIKTOK, (True, False), strict=True))
    _phone(conn, tmp_path, Chat=[_chat("TikTok", "c1", me, kim, title)])
    assert conn.execute("SELECT title FROM threads").fetchall() == [(title,)]
    assert "thread title" not in _names(conn, TIKTOK[1])
    assert title not in _people(case)


@pytest.mark.parametrize("title", [f"{TIKTOK[1]} \N{MONEY BAG}", "007", "\N{MONEY BAG}"])
def test_a_title_somebody_chose_is_still_shown(conn, tmp_path, title):
    me, kim = ((who, None, own) for who, own in zip(TIKTOK, (True, False), strict=True))
    _phone(conn, tmp_path, Chat=[_chat("TikTok", "c1", me, kim, title)])
    assert _names(conn, TIKTOK[1])["thread title"] == [title]


def test_a_list_with_only_the_other_side_names_it(conn, tmp_path):
    _excel(conn, tmp_path, f"{ALEX} Kim")
    actions.add_person(conn, "KIM", EXPERT)
    assert _proposed(conn) == [(ALEX, "KIM")]


# ---------------------------------------------------------------- a saved contact's number

SAVED = [
    # the account's app and identifier, and the number as the contact list writes it
    ("Native Messages", ALEX, ALEX),
    ("Native Messages", ALEX, "(919) 555-0102"),
    ("Native Messages", "9195550102", "(919) 555-0102"),
    ("SMS", ALEX, "(919) 555-0102"),
    ("SMS", ALEX, "919-555-0102"),
    ("SMS", "9195550102", "9195550102"),
    ("SMS", "(919) 555-0102", ALEX),
    ("SMS", "22395", "22395"),  # a short code
    ("WhatsApp", "19195550102@s.whatsapp.net", ALEX),
    ("WhatsApp", "19195550102@s.whatsapp.net", "919 555 0102"),
    ("Signal", ALEX, "1 919 555 0102"),
    ("Phone", "+447700900123", "+44 7700 900123"),
]


@pytest.mark.parametrize(("app", "ident", "saved"), SAVED)
def test_a_saved_contact_is_found_however_its_number_is_written(
    conn, case, tmp_path, app, ident, saved
):
    who: Who = (ident, None, False)
    _phone(
        conn,
        tmp_path,
        Contact=[_contact("Alexander Sokolov", saved)],
        Chat=[_chat(app, "c1", (OWN, None, True), who)],
    )
    actions.add_person(conn, "ALEXANDER SOKOLOV", EXPERT)
    assert _proposed(conn) == [(ident, "ALEXANDER SOKOLOV")]
    page = _people(case)
    assert "No account found" not in page
    # the number is the account's own, so the app is not in question
    assert "does not say which app" not in page


@pytest.mark.parametrize(
    ("app", "ident", "saved"),
    [
        ("Telegram", "9195550102", ALEX),  # bare digits there are a user id, never a number
        ("Telegram", "9195550102", "(919) 555-0102"),
        ("SMS", ALEX, "+19195550103"),
        ("SMS", ALEX, "555-0102"),  # no area code: not guessed
        ("SMS", "+449195550102", "9195550102"),
        ("SMS", "223951", "22395"),
        ("Instagram", "alexsokolov", "alex.sokolov"),
    ],
)
def test_another_number_or_id_is_not_taken_for_it(conn, tmp_path, app, ident, saved):
    who: Who = (ident, None, False)
    _phone(
        conn,
        tmp_path,
        Contact=[_contact("Marta Vidal", saved)],
        Chat=[_chat(app, "c1", (OWN, None, True), who)],
    )
    actions.add_person(conn, "MARTA VIDAL", EXPERT)
    assert _proposed(conn) == []


@pytest.mark.parametrize(
    ("app", "ident", "saved"),
    [
        ("Telegram", "9195550102", "9195550102"),
        ("unknown", "1364243771", "1364243771"),  # a number, or an id of an app not stated
        ("Instagram", "m.vidal.auto", "m.vidal.auto"),
        ("Native Messages", "marta@example.com", "marta@example.com"),
        ("Email", "marta@example.com", "Marta@Example.com"),
    ],
)
def test_an_id_that_is_no_number_keeps_the_word_on_its_app(conn, case, tmp_path, app, ident, saved):
    who: Who = (ident, None, False)
    _phone(
        conn,
        tmp_path,
        Contact=[_contact("Marta Vidal", saved)],
        Chat=[_chat(app, "c1", (OWN, None, True), who)],
    )
    actions.add_person(conn, "MARTA VIDAL", EXPERT)
    assert _proposed(conn) == [(ident, "MARTA VIDAL")]
    assert "The contact list does not say which app that is for." in _people(case)


def test_a_number_on_several_apps_is_found_on_each(conn, tmp_path):
    apps = [("SMS", ALEX), ("Native Messages", ALEX), ("WhatsApp", "19195550102@s.whatsapp.net")]
    _phone(
        conn,
        tmp_path,
        Contact=[_contact("Alexander Sokolov", "(919) 555-0102")],
        Chat=[
            _chat(app, f"c{i}", (OWN, None, True), (ident, None, False))
            for i, (app, ident) in enumerate(apps)
        ],
    )
    actions.add_person(conn, "ALEXANDER SOKOLOV", EXPERT)
    assert _proposed(conn) == sorted((ident, "ALEXANDER SOKOLOV") for _app, ident in apps)


def test_the_proposer_finds_the_accounts_the_expert_would(conn, tmp_path):
    """A contact names the same accounts as a number the expert writes (account_names.holders)."""
    idents = [ALEX, "9195550102", "919.555.0102", "19195550102@s.whatsapp.net", "22395", "alex92",
              "alex@example.com", "+447700900123", "7700900123"]  # fmt: skip
    apps = ["SMS", "Phone", "Native Messages", "WhatsApp", "Telegram", "Signal", "unknown"]
    chats = [
        _chat(app, f"{a}.{i}", (OWN, None, True), (ident, None, False))
        for a, app in enumerate(apps)
        for i, ident in enumerate(idents)
    ]
    entries = [*idents, "(919) 555-0102", "+1 919 555 0102", "Alex@Example.com", "0195550102"]
    _phone(
        conn, tmp_path, Contact=[_contact(f"C{i}", e) for i, e in enumerate(entries)], Chat=chats
    )
    stored = dict(conn.execute("SELECT name, identifier FROM contacts"))
    assert len(stored) == len(entries)
    named: dict[str, set[str]] = {name: set() for name in stored}
    for g in L.load(conn).groups.values():
        for s in g.names:
            if s.kind == "saved contact":
                named[s.text] |= set(g.account_ids)
    for name, entry in stored.items():
        assert named[name] == set(account_names.holders(conn, entry)), entry
    assert any(named.values())

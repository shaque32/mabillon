"""The builder of ClaimPart.untied_people: names a document gives that nobody tied to a record.

SYNTHETIC. A small case made here: LANG used the phone, VOSS is tied to one number, the expert
gave the name "the BURNER" to another, and the document names CW-1, the BUYER and the FENCE."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from core.audit.part_people import named, untied_people

LANG, VOSS = "person:lang", "person:voss"
A_LANG, A_VOSS, A_BURNER = "acct:lang", "acct:voss", "acct:burner"
DOC = (
    'Dana LANG ("LANG" or "SUBJECT-1") sold tools to an unknown man (the "BUYER"). A cooperating'
    ' witness ("CW-1") saw it. Another man (hereinafter, the "Fence") kept them near the lot'
    ' (the "HARBOR SITE"). Officers searched the house (the "SEARCH").'
)


@pytest.fixture
def conn():
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys = OFF")
    db.executescript((Path(__file__).parents[2] / "core/schema.sql").read_text())
    db.execute("PRAGMA foreign_keys = OFF")
    at = "2026-01-01T00:00:00Z"
    db.executemany(
        "INSERT INTO persons (id, name, created_by) VALUES (?, ?, 'expert:t')",
        [(LANG, "Dana Lang"), (VOSS, "Ivo Voss")],
    )
    db.execute("INSERT INTO person_aliases VALUES (?, 'the LOOKOUT', 'expert:t', ?)", (VOSS, at))
    db.executemany(
        "INSERT INTO accounts (id, source_id, locator, app, identifier) VALUES (?, 's', 'l', ?, ?)",
        [
            (A_LANG, "LINE", "+12025550111"),
            (A_VOSS, "SMS", "+12025550122"),
            (A_BURNER, "SMS", "+12025550133"),
        ],
    )
    db.execute(
        "INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, char_start, char_end, text)"
        " VALUES ('para:1', 'g', 1, 1, 0, 9, ?)",
        (DOC,),
    )
    for n, (action, payload) in enumerate(
        (
            ("account.names", {"identifier": "+1 (202) 555-0133", "names": ["the BURNER"]}),
            ("device.names", {"device_id": "dev:1", "names": ["the TARGET"]}),
        ),
        1,
    ):
        cols = [r[1] for r in db.execute("PRAGMA table_info(audit_log)")]
        row = {"seq": n, "actor": "expert:t", "at_utc": at, "action": action,
               "payload_json": json.dumps(payload)}  # fmt: skip
        db.execute(
            f"INSERT INTO audit_log ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [row.get(k, "x") for k in cols],
        )
    return db


def untied(conn, words, tied=(LANG, VOSS), accounts=(A_LANG, A_VOSS)):
    return untied_people(conn, words, tied, accounts)


@pytest.mark.parametrize(
    ("words", "want"),
    [
        ("CW-1 called LANG.", ("CW-1",)),
        ("the BUYER met VOSS", ("BUYER",)),
        ("BUYER's text to LANG", ("BUYER",)),
        ("he sold it to the Fence.", ("Fence",)),  # defined, and not in capitals
        ("the fence kept the tools", ("fence",)),  # the name, or a word: code cannot tell
        ("a man (the \"SCOUT\") texted LANG", ("SCOUT",)),  # defined in the claim itself
        ("RUDY texted LANG.", ("RUDY",)),  # in capitals, and nobody the case knows
        ("Individual-2 and Witness 3 called LANG", ("Individual-2", "Witness 3")),
        ("a confidential source texted LANG", ("confidential source",)),
        ("CW-1 and the BUYER spoke to CW-1", ("CW-1", "BUYER")),
        ("HAULER1 wrote to VOSS", ("HAULER1",)),  # a role with a number after it
        ("DEALER2 and SUBJECT1A called LANG", ("DEALER2", "SUBJECT1A")),
        ("GARCÍA texted LANG", ("GARCÍA",)),  # capitals in any alphabet
        ("MUN\u0303OZ-DÍAZ texted LANG", ("MUÑOZ-DÍAZ",)),  # its accents written apart
        ("ПЕТРОВ and 张伟 texted LANG", ("ПЕТРОВ", "张伟")),
        ("McDONALD and WEIß texted LANG", ("McDONALD", "WEIß")),
        ("A.B. texted LANG", ("A.B.",)),
    ],
)  # fmt: skip
def test_a_role_nobody_tied_is_an_untied_person(conn, words, want):
    assert untied(conn, words) == want


@pytest.mark.parametrize(
    "words",
    [
        "LANG texted VOSS.",
        "Dana Lang's message to Ivo Voss",
        "the LOOKOUT texted LANG",  # an alias an expert gave
        "on LINE, by SMS, at 9 PM EDT",
        "at the HARBOR SITE after the SEARCH",
        "the TARGET recorded it",  # a phone an expert named
        "the other KEDZIE YARD phone",
        'the message "CW-1 IS A RAT"',  # the record's words, not the claim's
        "user ID UWMUX2P3",
        "user ID HE4RT9WW",
        "PHONE1 and DEVICE2",  # things with a number after them
        "at 9 P.M. in the U.S.",
        "an iOS phone",
        '"GARCÍA" was in the message',
        "buyer.fence@example.com wrote",
        "a langoustine for voss",
    ],
)
def test_what_is_no_untied_person(conn, words):
    assert untied(conn, words) == ()


def test_a_person_of_the_case_counts_only_when_tied_to_these_records(conn):
    assert untied(conn, "LANG texted VOSS.", tied=(LANG,)) == ("VOSS",)
    assert untied(conn, "the LOOKOUT called", tied=(LANG,)) == ("the LOOKOUT",)
    assert untied(conn, "Voss called", tied=()) == ("Voss",)


def test_a_name_for_a_number_means_that_number_and_no_person(conn):
    """The expert said which number the BURNER is, not who held it: on its records it is that
    number, and on others it is nobody."""
    assert untied(conn, "the BURNER called LANG", accounts=(A_LANG, A_BURNER)) == ()
    assert untied(conn, "the BURNER called LANG") == ("the BURNER",)
    assert named(conn, "the BURNER called LANG")[0] == ("the BURNER", None, "+1 (202) 555-0133")


def test_a_name_that_two_people_share_ties_neither(conn):
    conn.execute(
        "INSERT INTO persons (id, name, created_by) VALUES ('person:v2', 'Ada Voss', 'expert:t')"
    )
    assert untied(conn, "VOSS called", tied=(VOSS,)) == ("VOSS",)
    assert untied(conn, "Ivo Voss called", tied=(VOSS,)) == ()

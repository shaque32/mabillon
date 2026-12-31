"""Who used a phone, and who that person is.

An account an expert confirmed, a name the document gives somebody and a decision on a record all
belong to a person. They used to hang on the phone: naming another user handed them to the next
person (bug hunt of 2026-12-30, P4 and I9), and one person with two phones became two people whom
no claim could name (I20). A person now has an id of their own, which never stands for anybody
else, and the examiner says whether a name means somebody the case already has.

Made-up phones, numbers and messages, read by the real importer; the scripted answers of a stand-in
model."""

from __future__ import annotations

import html
import json
import random
import re
import sqlite3
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest

import cli.main
from core.audit import zone_hold
from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import run_checks
from core.audit.readable import case_names
from core.audit.rules import decide_verdict
from core.bundle import verify
from core.contracts import (
    Assumption,
    CheckOutcome,
    Claim,
    ClaimStatus,
    ClaimType,
    EvidenceItem,
    EvidenceStatus,
    IdentityLinkStatus,
    ProvenanceTier,
    SourceRef,
    Stance,
    Verdict,
    evidence_id,
)
from core.db import apply_schema
from core.identity import aliases, phone_users
from core.identity.links import link_id, propose_links
from core.ingest.ufdr import UfdrImporter
from core.pipeline import load_stipulations
from core.report.html import render_report
from core.report.names import Names
from core.review import actions, audit_log
from core.review.actions import ReviewError
from eval.synthetic.ufdr import field, many, model, one, party, report_xml, ts_field, write_package
from tests.checks.helpers import check as run_one
from tests.checks.helpers import window
from tests.fake_model import FakeModel
from tests.test_assumption_filler import DRAFT

EXPERT, OTHER = "expert:Dana Examiner", "expert:Lee Second"
META = [("Device Name", "Phone"), ("Model", "Galaxy S22")]
META += [("Time zone", "(UTC-05:00) New York (America)")]
# an account as a message names it: its number or id, the name the phone shows, the phone's own
ONE, TWO = ("+12125550100", "D", True), ("+12125550177", "M", True)
KIM = ("+12125550133", "Kim", False)
KIMS, NORTH = ("888", "Kim", True), ("777001", "northstar", False)
MONEY = "the money is in the car"
PHONE1, PHONE2 = "dev:item1", "dev:item2"
NORTHSTAR = "acct:item3:Telegram:777001"
AT = "2026-03-10T15:00:00.000-05:00"


def _msg(app: str, frm: tuple, to: tuple, body: str, at: str = AT) -> str:
    return model(
        "InstantMessage",
        field("Source", app),
        one("From", party(*frm)),
        many("To", [party(*to)]),
        field("Body", body),
        ts_field("TimeStamp", at),
    )


def _chat(app: str, a: tuple, b: tuple, *messages: str) -> str:
    return model(
        "Chat",
        field("Source", app),
        field("Id", f"{a[0]}-{b[0]}"),
        many("Participants", [party(*a), party(*b)]),
        many("Messages", messages, "InstantMessage"),
    )


def _phone(conn: sqlite3.Connection, folder: Path, sid: str, *chats: str) -> None:
    path = folder / f"{sid}.ufdr"
    write_package(path, report_xml({"Chat": list(chats)}, META))
    UfdrImporter(source_id=sid).import_source(path, conn)


@pytest.fixture
def conn(tmp_path) -> sqlite3.Connection:
    """Two phones with a text each, and a third on which Telegram 777001 writes MONEY."""
    c = sqlite3.connect(":memory:")
    c.execute("PRAGMA foreign_keys = ON")
    apply_schema(c)
    _phone(c, tmp_path, "item1", _chat("SMS", ONE, KIM, _msg("SMS", ONE, KIM, "hey")))
    _phone(c, tmp_path, "item2", _chat("SMS", TWO, KIM, _msg("SMS", TWO, KIM, "yo")))
    texts = _chat("Telegram", KIMS, NORTH, _msg("Telegram", NORTH, KIMS, MONEY))
    _phone(c, tmp_path, "item3", texts)
    yield c
    c.close()


def _named(conn: sqlite3.Connection, device: str, name: str, by: str = EXPERT, **more) -> str:
    """State who used a phone; the id of that person."""
    actions.stipulate_device_owner(conn, device, name, by, **more)
    return _user(conn, device)


def _user(conn: sqlite3.Connection, device: str) -> str:
    return conn.execute(
        "SELECT person_id FROM stipulations WHERE subject_id = ?", (device,)
    ).fetchone()[0]


def _people(conn: sqlite3.Connection) -> dict[str, str]:
    return dict(conn.execute("SELECT id, name FROM persons ORDER BY id"))


def _whose(conn: sqlite3.Connection, account: str = NORTHSTAR) -> list[tuple[str, str]]:
    """Each link of an account: the person's name and what was decided."""
    return conn.execute(
        "SELECT p.name, l.status FROM identity_links l JOIN persons p ON p.id = l.person_id"
        " WHERE l.account_id = ? ORDER BY p.name",
        (account,),
    ).fetchall()


def _confirmed(conn: sqlite3.Connection, person: str, account: str = NORTHSTAR) -> str:
    return actions.link_account(conn, account, person, EXPERT, "He gives his name in this chat.")


def _withdraw(conn: sqlite3.Connection, device: str) -> None:
    actions.withdraw_stipulation(conn, f"stip:device_owner:{device}", EXPERT)


def _log(conn: sqlite3.Connection, action: str) -> list[dict]:
    return [
        json.loads(p)
        for (p,) in conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq", (action,)
        )
    ]


def _entries(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]


def _replayed(conn: sqlite3.Connection) -> list[str]:
    """What verify-bundle finds wrong with the people, their accounts and who used each phone."""
    out = verify._Out()
    for check in (verify._stipulations, verify._identity, verify._aliases):
        check(conn, out)
    assert audit_log.verify_chain(conn)
    return [f"{f.check}: {f.detail}" for f in out.items if f.level == verify.FAIL]


def _report(conn: sqlite3.Connection) -> str:
    page = re.sub(r"</?(?:a|b|span|strong)\b[^>]*>", "", render_report(conn))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def _decided(  # noqa: ANN202
    conn: sqlite3.Connection,
    text: str,
    answer: dict,
    kind: ClaimType,
    accepted: Callable[[list[Assumption]], list[EvidenceItem]] = lambda _made: [],
):
    """A claim's verdict and checks: the model's scripted answer through the real filler, checks
    and rules. accepted: the records an expert accepted for its questions; nothing by default."""
    if conn.execute("SELECT 1 FROM sources WHERE id = 'doc'").fetchone() is None:
        conn.execute(
            "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
            " imported_at_utc) VALUES ('doc', 'govdoc', 'unknown', 'not_applicable', 'a.pdf', ?,"
            " '2026-12-30T00:00:00Z')",
            ("0" * 64,),
        )
        conn.execute("INSERT INTO govdocs VALUES ('gd', 'doc', 'Affidavit', 'affidavit')")
    conn.execute(
        "INSERT OR REPLACE INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label, text,"
        " char_start, char_end) VALUES ('p1', 'gd', 1, 1, '1', ?, 0, ?)",
        (text, len(text)),
    )
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": [answer]})), conn, template=DRAFT
    )
    claim = Claim(
        id="X1", paragraph_id="p1", text=text, claim_type=kind, status=ClaimStatus.ACCEPTED
    )
    made = TemplateAssumptionBuilder(filler).build(claim)
    checks = [r for a in made for r in run_checks(a, conn)]
    verdict = decide_verdict(claim, made, accepted(made), checks, load_stipulations(conn), "run:x")
    return verdict, checks, [d.reason for d in filler.drops]


def _wrote(name: str) -> tuple[str, dict, ClaimType]:
    answer = {"template_id": "sender", "quoted_text": MONEY, "people": [name]}
    return f'{name} wrote "{MONEY}".', answer, ClaimType.COMMUNICATION


# ---------------------------------------------------------------- what was confirmed for a person


def test_a_confirmed_account_stays_with_the_person_it_was_confirmed_for(conn):
    """The examiner names the wrong user, ties an account and another name to that person, then
    names the right user. Nobody confirmed that either is the right user's."""
    first = _named(conn, PHONE1, "Daniel Petrov")
    _confirmed(conn, first)
    actions.set_aliases(conn, first, ["HAL"], EXPERT)
    second = _named(conn, PHONE1, "Marcus Reyes")
    assert second != first
    assert _whose(conn) == [("Daniel Petrov", "confirmed")]
    assert [(a.person_id, a.alias) for a in aliases.stored(conn)] == [(first, "HAL")]
    assert _people(conn) == {first: "Daniel Petrov", second: "Marcus Reyes"}
    said = _report(conn)
    assert "that the document's HAL is Daniel Petrov." in said
    assert not re.search(r"777001[^.]*Marcus Reyes", said)
    # the account is Petrov's, as the expert confirmed: what it wrote is not Reyes's
    verdict, checks, _drops = _decided(conn, *_wrote("REYES"))
    assert verdict.verdict is Verdict.CONTRADICTED
    (sender,) = [c for c in checks if c.check_name == "sender"]
    assert f"telegram 777001 is {first}'s" in sender.detail
    assert f"777001 is {second}'s" not in sender.detail
    assert not _replayed(conn)


def test_two_users_named_the_wrong_way_round_and_put_right_keep_their_accounts(conn):
    """The account is Petrov's, and it was confirmed for him. Swapping the two phones' users used
    to leave it with Reyes, so a true claim about Petrov read as contradicted."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    reyes = _named(conn, PHONE2, "Marcus Reyes")
    _confirmed(conn, petrov)
    _named(conn, PHONE1, "Marcus Reyes", person_id=reyes)
    _named(conn, PHONE2, "Daniel Petrov", person_id=petrov)
    assert (_user(conn, PHONE1), _user(conn, PHONE2)) == (reyes, petrov)
    assert _whose(conn) == [("Daniel Petrov", "confirmed")]
    assert _people(conn) == {petrov: "Daniel Petrov", reyes: "Marcus Reyes"}
    verdict, checks, _drops = _decided(conn, *_wrote("PETROV"))
    assert [c.outcome for c in checks if c.check_name == "sender"] == [CheckOutcome.PASS]
    assert verdict.verdict is not Verdict.CONTRADICTED
    assert not _replayed(conn)


def test_a_name_written_wrong_is_put_right_and_everything_stays(conn):
    person = _named(conn, PHONE1, "Dnaiel Petrof")
    lid = _confirmed(conn, person)
    actions.set_aliases(conn, person, ["HAL"], EXPERT)
    assert _named(conn, PHONE1, "Daniel Petrov", OTHER, person_id=person) == person
    assert _people(conn) == {person: "Daniel Petrov"}
    assert _whose(conn) == [("Daniel Petrov", "confirmed")]
    assert [a.alias for a in aliases.stored(conn)] == ["HAL"]
    (stated,) = load_stipulations(conn)
    assert stated.statement == "Daniel Petrov used Phone (dev:item1)."
    assert stated.decided_by == OTHER
    last = _log(conn, "stipulation.confirm")[-1]
    assert (last["person"], last["person_id"]) == ("Daniel Petrov", person)
    assert last["name_was"] == "Dnaiel Petrof"
    assert lid == link_id(NORTHSTAR, person)
    assert not _replayed(conn)


def test_the_same_statement_again_records_nothing(conn):
    """A page sent twice: nothing it says is new, so no verdict is out of date because of it."""
    _named(conn, PHONE1, "Daniel Petrov")
    before = _entries(conn), list(conn.iterdump())
    _named(conn, PHONE1, "Daniel Petrov")
    assert (_entries(conn), list(conn.iterdump())) == before


def test_the_same_name_spelled_in_capitals_is_the_same_person(conn):
    person = _named(conn, PHONE1, "DANIEL PETROV")
    _confirmed(conn, person)
    assert _named(conn, PHONE1, "Daniel  Petrov") == person
    assert _whose(conn) == [("Daniel  Petrov", "confirmed")]
    assert not _replayed(conn)


def test_a_user_named_by_mistake_leaves_when_nothing_was_confirmed_for_them(conn):
    """A name with a slip in it does not stay in the case as a second person, whom every claim
    with that last name would then also mean. What was only proposed for them goes too."""
    first = _named(conn, PHONE1, "Kim Vale")
    propose_links(conn)
    asked = [r[0] for r in conn.execute("SELECT id FROM identity_links ORDER BY id")]
    assert asked, "the phone's contact Kim is proposed for a Kim"
    actions.decide_identity_link(conn, asked[0], IdentityLinkStatus.REJECTED, EXPERT, "Not hers.")
    second = _named(conn, PHONE1, "Ann Vale", OTHER)
    assert _people(conn) == {second: "Ann Vale"}
    assert not conn.execute("SELECT 1 FROM identity_links WHERE person_id = ?", (first,)).fetchone()
    (gone,) = _log(conn, "person.remove")
    assert (gone["person_id"], gone["name"], gone["links_removed"]) == (first, "Kim Vale", asked)
    assert not _replayed(conn)


def test_a_person_the_document_names_stays_when_they_are_no_longer_a_phones_user(conn):
    added = actions.add_person(conn, "ELENA REYES", EXPERT)
    _named(conn, PHONE1, "ELENA REYES", person_id=added)
    second = _named(conn, PHONE1, "Ann Vale")
    assert _people(conn) == {added: "ELENA REYES", second: "Ann Vale"}
    assert not _log(conn, "person.remove")
    assert not _replayed(conn)


def test_a_user_who_was_withdrawn_keeps_their_accounts_when_another_is_named(conn):
    first = _named(conn, PHONE1, "Daniel Petrov")
    _confirmed(conn, first)
    _withdraw(conn, PHONE1)
    second = _named(conn, PHONE1, "Marcus Reyes")
    assert second != first and _whose(conn) == [("Daniel Petrov", "confirmed")]
    # named again, they are the person they were, on the same phone and by the same name
    assert _named(conn, PHONE1, "Daniel Petrov") == first
    assert _people(conn) == {first: "Daniel Petrov"}
    assert not _replayed(conn)


def test_an_id_never_stands_for_two_people(conn):
    """The accounts, the other names and the decisions on records all hang on a person's id, so the
    id of somebody who left the case is not given to anybody else, by either way in."""
    first = _named(conn, PHONE1, "Ann Lee")
    second = _named(conn, PHONE1, "Bob Ray")
    third = _named(conn, PHONE1, "Cat Moss")
    assert len({first, second, third}) == 3 and _people(conn) == {third: "Cat Moss"}
    # another Ann Lee, on another phone: the first one's id is taken, though she left
    assert _named(conn, PHONE2, "Bob Ray") not in {first, second, third}
    # and so is the id a person added by name would get
    assert second == "person:bob-ray"
    actions.withdraw_stipulation(conn, f"stip:device_owner:{PHONE2}", EXPERT)
    assert not _replayed(conn)


def test_many_people_of_one_name_never_share_an_id(conn):
    seen = [_named(conn, PHONE1, "Ann Lee")]
    for n in range(4):
        _named(conn, PHONE1, f"Someone {'abcd'[n] * 3}")
        seen.append(_named(conn, PHONE2, "Ann Lee"))
        _named(conn, PHONE2, f"Nobody {'abcd'[n] * 3}")
    # the same name on the same phone is the same person; on another phone it is not, by itself
    assert len(set(seen)) == 2


# ---------------------------------------------------------------- one person, two phones


def test_one_person_with_two_phones_is_one_person(conn):
    person = _named(conn, PHONE1, "Marcus Reyes")
    assert _named(conn, PHONE2, "Marcus Reyes", OTHER, person_id=person) == person
    assert _people(conn) == {person: "Marcus Reyes"}
    answer = {"template_id": "sender", "quoted_text": "yo", "people": ["REYES"]}
    verdict, checks, drops = _decided(conn, 'REYES sent "yo".', answer, ClaimType.COMMUNICATION)
    assert not drops
    assert [c.outcome for c in checks if c.check_name == "sender"] == [CheckOutcome.PASS]
    assert verdict.verdict is not Verdict.CONTRADICTED
    # the line that says why the phone's accounts are theirs stands once for each phone
    detail = " ".join(c.detail for c in checks)
    for device in (PHONE1, PHONE2):
        line = f"{person} = owner accounts of {device}, per confirmed stipulation"
        assert detail.count(line) <= 1
    assert case_names(conn).person(person) == "Marcus Reyes (the user of item1 and item2)"
    assert not _replayed(conn)


def test_a_person_with_an_id_of_their_own_reads_as_the_phones_user(conn):
    _named(conn, PHONE1, "Ann Lee")
    person = _named(conn, PHONE1, "Marcus Reyes")
    assert not person.endswith(":owner")
    assert case_names(conn).person(person) == "Marcus Reyes (the user of item1)"
    _verdict, checks, _drops = _decided(conn, *_wrote("REYES"))
    line = f"{person} = owner accounts of dev:item1, per confirmed stipulation"
    assert any(c.detail.count(line) == 1 for c in checks)


def test_one_name_on_two_phones_is_two_people_until_the_examiner_says_otherwise(conn):
    first, second = _named(conn, PHONE1, "Marcus Reyes"), _named(conn, PHONE2, "Marcus Reyes")
    assert first != second
    assert not _replayed(conn)


def test_a_name_put_right_on_one_phone_is_put_right_on_every_phone(conn):
    person = _named(conn, PHONE1, "Marcus Reys")
    _named(conn, PHONE2, "Marcus Reys", person_id=person)
    _named(conn, PHONE2, "Marcus Reyes", OTHER, person_id=person)
    said = {s.subject_id: s.statement for s in load_stipulations(conn)}
    assert said == {
        PHONE1: "Marcus Reyes used Phone (dev:item1).",
        PHONE2: "Marcus Reyes used Phone (dev:item2).",
    }
    assert _people(conn) == {person: "Marcus Reyes"}
    assert not _replayed(conn)


def test_a_withdrawn_phone_keeps_the_words_that_were_withdrawn(conn):
    person = _named(conn, PHONE1, "Marcus Reys")
    _named(conn, PHONE2, "Marcus Reys", person_id=person)
    _withdraw(conn, PHONE1)
    _named(conn, PHONE2, "Marcus Reyes", person_id=person)
    said = {s.subject_id: (s.status.value, s.statement) for s in load_stipulations(conn)}
    assert said[PHONE1] == ("rejected", "Marcus Reys used Phone (dev:item1).")
    assert said[PHONE2] == ("confirmed", "Marcus Reyes used Phone (dev:item2).")
    assert not _replayed(conn)


def test_another_user_on_one_of_two_phones_leaves_the_person_on_the_other(conn):
    person = _named(conn, PHONE1, "Marcus Reyes")
    _named(conn, PHONE2, "Marcus Reyes", person_id=person)
    second = _named(conn, PHONE1, "Ann Lee")
    assert _people(conn) == {person: "Marcus Reyes", second: "Ann Lee"}
    assert _user(conn, PHONE2) == person
    assert not _replayed(conn)


def test_only_a_person_in_the_case_can_be_the_person(conn):
    with pytest.raises(ReviewError, match="no person person:nobody"):
        _named(conn, PHONE1, "Ann Lee", person_id="person:nobody")
    assert not _people(conn) and not _log(conn, "stipulation.confirm")


# ---------------------------------------------------------------- one person's phones in a claim

NOTE = "note to self"
DAY = {
    "as_written": "On March 10, 2026",
    "start": "2026-03-10T00:00",
    "end": "2026-03-11T00:00",
    "zone": "phone",
}


@pytest.fixture
def both(tmp_path) -> sqlite3.Connection:
    """Marcus Reyes used both phones: each texted Kim once, and one texted the other, which both
    hold."""
    c = sqlite3.connect(":memory:")
    c.execute("PRAGMA foreign_keys = ON")
    apply_schema(c)
    first, second = ("+12125550100", "Me 1", False), ("+12125550177", "Me 2", False)
    _phone(
        c,
        tmp_path,
        "item1",
        _chat("SMS", ONE, KIM, _msg("SMS", ONE, KIM, "hey")),
        _chat("SMS", ONE, second, _msg("SMS", ONE, second, NOTE)),
    )
    _phone(
        c,
        tmp_path,
        "item2",
        _chat("SMS", TWO, KIM, _msg("SMS", TWO, KIM, "yo")),
        _chat("SMS", TWO, first, _msg("SMS", first, TWO, NOTE)),
    )
    with c:
        c.execute("UPDATE devices SET timezone = 'America/New_York'")
    for phone in (PHONE1, PHONE2):
        actions.answer_zone_question(c, phone, zone_hold.KEPT, EXPERT)
    _named(c, PHONE2, "Marcus Reyes", person_id=_named(c, PHONE1, "Marcus Reyes"))
    yield c
    c.close()


def _one_check(conn: sqlite3.Connection, text: str, kind: ClaimType, **answer):  # noqa: ANN202
    """The verdict on a claim about REYES, and what its one check says."""
    verdict, checks, drops = _decided(conn, text, {"people": ["REYES"], **answer}, kind)
    assert not drops, drops
    (check,) = [c for c in checks if c.check_name in ("sender", "count", "absence")]
    person = _user(conn, PHONE1)
    told = 0 if check.detail.startswith("None found.") else 1
    for phone in (PHONE1, PHONE2):  # why the accounts are theirs, once for each phone
        line = f"{person} = owner accounts of {phone}, per confirmed stipulation"
        assert check.detail.count(line) == told, check.detail
    return verdict.verdict, check


@pytest.mark.parametrize(
    ("words", "phones", "found"),
    [
        ("yo", ["Item 2"], True),
        ("yo", ["Item 1"], False),
        ("yo", [], True),  # a claim that names the person alone is looked for on both
        ("hey", [], True),
        (NOTE, [], True),  # from one of their phones to the other
        (NOTE, ["Item 2"], True),
    ],
)
def test_a_claim_is_looked_for_on_the_phone_it_names_or_on_both(both, words, phones, found):
    where = f" from {phones[0]}" if phones else ""
    verdict, check = _one_check(
        both,
        f'REYES sent "{words}"{where}.',
        ClaimType.COMMUNICATION,
        template_id="sender",
        quoted_text=words,
        phones=phones,
    )
    assert check.outcome is (CheckOutcome.PASS if found else CheckOutcome.INCONCLUSIVE)
    assert verdict is Verdict.UNPROVEN  # a check alone never settles who wrote it (rule 3c'')
    assert "received by" not in check.detail


def _texts(n: int, phone: str, number: str) -> tuple[str, dict]:
    texts = f"{n} text message{'s' if n > 1 else ''}"
    return f"On March 10, 2026, REYES and {number} exchanged {texts} on {phone}.", {
        "template_id": "message_count",
        "count": {"value": n},
        "channels": ["SMS"],
        "window": DAY,
        "phones": [phone],
        "accounts": [{"as_written": number, "app": "SMS"}],
    }


@pytest.mark.parametrize("phone", ["Item 1", "Item 2"])
def test_a_count_on_a_named_phone_counts_that_phone_alone(both, phone):
    text, answer = _texts(1, phone, "+12125550133")
    _verdict, check = _one_check(both, text, ClaimType.COUNT, **answer)
    assert check.detail.startswith("Counted 1; the claim says exactly 1.")


@pytest.mark.parametrize(("phone", "other"), [(PHONE1, TWO), (PHONE2, ONE)])
def test_a_count_between_the_two_phones_of_one_person_names_no_sides(both, phone, other):
    text, answer = _texts(1, "Item 1" if phone == PHONE1 else "Item 2", other[0])
    verdict, *_ = _decided(both, text, {"people": ["REYES"], **answer}, ClaimType.COUNT)
    assert verdict.verdict is Verdict.UNPROVEN
    own = both.execute(
        "SELECT id FROM accounts WHERE identifier = ? AND device_id IS NOT NULL", (other[0],)
    ).fetchone()
    found = run_one(
        both,
        "message_count",
        person_ids=[_user(both, PHONE1)],
        account_ids=list(own),
        device_ids=[phone],
        channels=["SMS"],
        window=window(datetime(2026, 3, 10), datetime(2026, 3, 11), "On March 10, 2026"),
        expected_count=1,
        count_op="eq",
        each_way=True,  # "exchanged"
    )
    assert found.outcome is CheckOutcome.INCONCLUSIVE
    assert found.detail.startswith(
        "Cannot count by direction: the two sides share an account, so which side sent a message "
        "is not known."
    )


@pytest.mark.parametrize(("phones", "held"), [([], 2), (["Item 1"], 1), (["Item 2"], 1)])
def test_an_absence_is_searched_on_the_phone_it_names_or_on_both(both, phones, held):
    where = f" on {phones[0]}" if phones else ""
    verdict, check = _one_check(
        both,
        f"On March 10, 2026, REYES had no contact with +12125550133{where}.",
        ClaimType.ABSENCE,
        template_id="no_contact",
        phones=phones,
        window=DAY,
        accounts=[{"as_written": "+12125550133", "app": "SMS"}],
    )
    assert check.detail.startswith(f"Found {held} inside the window")
    assert verdict is Verdict.CONTRADICTED


# ---------------------------------------------------------------- whom a name could also mean


def _asked(conn: sqlite3.Connection, device: str, name: str) -> list[tuple[str, str]]:
    """Whom the examiner is asked about: each one's name, and whether they are this phone's user."""
    q = phone_users.question(conn, device, name)
    return [(k.name, k.here) for k in q.people] if q.open else []


@pytest.mark.parametrize(
    ("typed", "asked"),
    [
        ("Marcus Reyes", True),
        ("MARCUS REYES", True),
        ("M. Reyes", True),  # the last name is how the audit finds a sender
        ("Elena Reyes", True),
        ("Reyes", True),
        ("the DRIVER", True),  # the document's other name for them
        ("Daniel Petrov", False),
        ("Marcus Webb", False),
    ],
)
def test_a_name_that_could_mean_somebody_in_the_case_is_asked_about(conn, typed, asked):
    person = _named(conn, PHONE1, "Marcus Reyes")
    actions.set_aliases(conn, person, ["DRIVER"], EXPERT)
    q = phone_users.question(conn, PHONE2, typed)
    assert q.open is asked
    assert [(k.person_id, k.name, k.devices, k.here) for k in q.people] == (
        [(person, "Marcus Reyes", (PHONE1,), "")] if asked else []
    )


def test_a_phone_with_a_user_is_asked_whether_the_name_or_the_person_changes(conn):
    """ "Dnaiel Petrof" put right and somebody else named in his place read the same."""
    _named(conn, PHONE1, "Dnaiel Petrof")
    assert _asked(conn, PHONE1, "Daniel Petrov") == [("Dnaiel Petrof", "confirmed")]
    assert _asked(conn, PHONE1, "DNAIEL  PETROF") == []  # his own name
    # with somebody in the case whom the new name could mean as well
    added = actions.add_person(conn, "ANN LEE", EXPERT)
    asked = phone_users.question(conn, PHONE1, "Ann Lee").people
    assert [(k.name, k.devices) for k in asked] == [("Dnaiel Petrof", (PHONE1,)), ("ANN LEE", ())]
    assert asked[1].person_id == added


def test_a_withdrawn_user_is_asked_about_only_for_a_name_like_theirs(conn):
    _named(conn, PHONE1, "Daniel Petrov")
    _withdraw(conn, PHONE1)
    assert _asked(conn, PHONE1, "Daniel Petrov") == []
    assert _asked(conn, PHONE1, "Marcus Reyes") == []
    assert _asked(conn, PHONE1, "Dan Petrov") == [("Daniel Petrov", "rejected")]


def test_the_same_name_for_the_same_phone_is_not_asked_about(conn):
    """Petrov, somebody else, and Petrov again: he kept his account, so he is still in the case.
    While the phone has another user, what changes is asked, and he is one of the answers."""
    first = _named(conn, PHONE1, "Daniel Petrov")
    _confirmed(conn, first)
    _named(conn, PHONE1, "Marcus Reyes")
    assert _asked(conn, PHONE1, "Daniel Petrov") == [
        ("Marcus Reyes", "confirmed"),
        ("Daniel Petrov", ""),
    ]
    _withdraw(conn, PHONE1)
    assert _asked(conn, PHONE1, "Daniel Petrov") == []
    assert _named(conn, PHONE1, "Daniel Petrov") == first
    # unless it could mean somebody else in the case as well
    _withdraw(conn, PHONE1)
    _named(conn, PHONE2, "Boris Petrov")
    assert _asked(conn, PHONE1, "Daniel Petrov") == [
        ("Daniel Petrov", "rejected"),
        ("Boris Petrov", ""),
    ]


def test_the_same_name_is_asked_about_once_it_is_the_other_phones_user(conn):
    """Petrov was named for this phone by mistake and is the other phone's user now. His name for
    this one again would give one person two phones, which only the examiner can say."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    _named(conn, PHONE2, "Daniel Petrov", person_id=petrov)
    reyes = _named(conn, PHONE1, "Marcus Reyes")
    q = phone_users.question(conn, PHONE1, "Daniel Petrov")
    assert [(k.person_id, k.devices, k.here) for k in q.people] == [
        (reyes, (PHONE1,), "confirmed"),
        (petrov, (PHONE2,), ""),
    ]
    assert q.answer(phone_users.ANOTHER, [reyes]) is None  # nobody showed them Petrov
    said = q.answer(phone_users.ANOTHER, [reyes, petrov])
    assert _named(conn, PHONE1, said.name, apart_from=said.apart_from) not in (reyes, petrov)


def test_a_withdrawn_user_who_is_the_other_phones_user_is_asked_about_too(conn):
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    _withdraw(conn, PHONE1)
    _named(conn, PHONE2, "Daniel Petrov", person_id=petrov)
    q = phone_users.question(conn, PHONE1, "Dan Petrov")
    assert [(k.person_id, k.devices, k.here) for k in q.people] == [(petrov, (PHONE2,), "")]
    # as somebody from the other phone he keeps the name he has there
    assert q.answer(petrov, [petrov]) == phone_users.Answer("Daniel Petrov", petrov)
    assert _asked(conn, PHONE1, "Daniel Petrov") == [("Daniel Petrov", "")]


def test_a_statement_nobody_answered_for_joins_no_two_phones(conn):
    """The action itself, as a script calls it: what the page and the command line ask is not
    decided for the examiner."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    _named(conn, PHONE2, "Daniel Petrov", person_id=petrov)
    assert _named(conn, PHONE1, "Daniel Petrov") == petrov  # he stands for both
    _named(conn, PHONE1, "Marcus Reyes")
    assert _named(conn, PHONE1, "Daniel Petrov") != petrov
    assert _user(conn, PHONE2) == petrov


def test_an_answer_counts_once_everybody_the_name_could_mean_was_shown(conn):
    person = _named(conn, PHONE1, "Marcus Reyes")
    q, new = phone_users.question(conn, PHONE2, "M. Reyes"), phone_users.ANOTHER
    for chosen in ("", person, new):
        assert q.answer(chosen, []) is None
    assert q.answer("", [person]) is None
    assert q.answer("person:nobody", [person]) is None
    # somebody from another phone keeps the name they are known by there
    said = q.answer(person, [person])
    assert (said.name, said.person_id) == ("Marcus Reyes", person)
    said = q.answer(new, [person])
    assert (said.name, said.person_id, said.apart_from) == ("M. Reyes", None, (person,))
    # the phone's own user takes the name as it was typed
    q = phone_users.question(conn, PHONE1, "Marcus Webb")
    assert q.answer(person, [person]).name == "Marcus Webb"
    # a name that tells needs no answer, and one that does not go with the name is not taken
    q = phone_users.question(conn, PHONE2, "Ann Lee")
    assert q.answer("", []) == phone_users.Answer("Ann Lee", None)
    assert q.answer(person, [person]) is None


def test_the_answer_that_somebody_else_used_it_counts_for_the_same_name_too(conn):
    """The form that changes a phone's user always asks, so the examiner may type the name again
    and say that it is another person."""
    person = _named(conn, PHONE1, "Marcus Reyes")
    q = phone_users.question(conn, PHONE1, "marcus reyes")
    assert not q.open
    assert q.answer(person, [person]) == phone_users.Answer("marcus reyes", person)
    assert q.answer(phone_users.ANOTHER, [person]).apart_from == (person,)
    # but whoever else has the name is shown first
    other = _named(conn, PHONE2, "Marcus Reyes", apart_from=[person])
    q = phone_users.question(conn, PHONE1, "marcus reyes")
    assert [k.person_id for k in q.people] == [person, other] and not q.open
    assert q.answer(person, [person]) == phone_users.Answer("marcus reyes", person)
    assert q.answer(phone_users.ANOTHER, [person]) is None
    assert q.answer(phone_users.ANOTHER, [person, other]).apart_from == (person, other)


@pytest.mark.parametrize("between", ["", "Marcus Reyes"])
def test_an_answer_nobody_asked_for_counts_all_the_same(conn, between):
    """Petrov is withdrawn, or somebody else was named in his place and withdrawn. His name typed
    for the phone again is his, so nothing is asked. An answer given all the same, on the command
    line or once a name was put right, is taken at its word."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    if not between:  # else he left the case, and only the log has him
        _confirmed(conn, petrov)
    else:
        _named(conn, PHONE1, between)
    _withdraw(conn, PHONE1)
    q, new = phone_users.question(conn, PHONE1, "Daniel Petrov"), phone_users.ANOTHER
    assert not q.open and [k.person_id for k in q.people] == [petrov]
    assert q.answer("", []) == phone_users.Answer("Daniel Petrov", None)
    assert q.answer(petrov, [petrov]) == phone_users.Answer("Daniel Petrov", petrov)
    assert q.answer(new, [petrov]) == phone_users.Answer("Daniel Petrov", None, (petrov,))
    assert q.answer(new, []) is None  # it is another person than somebody they were not shown
    assert q.answer("person:nobody", [petrov]) is None
    second = _answered(conn, new)
    assert second != petrov
    assert _whose(conn) == ([("Daniel Petrov", "confirmed")] if not between else [])
    _withdraw(conn, PHONE1)
    assert _named(conn, PHONE1, "Daniel Petrov") == second  # the last one named so
    assert not _replayed(conn)


def test_an_answer_for_a_phone_nobody_was_named_for_is_about_nobody(conn):
    q = phone_users.question(conn, PHONE1, "Daniel Petrov")
    assert not q.open and not q.people
    assert q.answer(phone_users.ANOTHER, []) == phone_users.Answer("Daniel Petrov", None, ())
    assert q.answer(phone_users.first_id(PHONE1), []) is None  # nobody the case has


def test_another_person_of_the_same_name_is_another_person(conn):
    """The examiner says so: somebody else used this phone, who has the same name."""
    first = _named(conn, PHONE1, "Marcus Reyes")
    _confirmed(conn, first)
    second = _named(conn, PHONE1, "Marcus Reyes", apart_from=[first])
    assert second != first
    assert _whose(conn) == [("Marcus Reyes", "confirmed")]
    assert link_id(NORTHSTAR, first) == conn.execute("SELECT id FROM identity_links").fetchone()[0]
    assert not _replayed(conn)


@pytest.mark.parametrize("seed", range(13))  # in the last one two of one name use one phone
def test_an_examiner_who_knows_everybody_never_makes_two_people_of_one(conn, seed):
    """Four people, two of one name, are named for three phones in any order, each time as the
    question asks. The case never holds one of them twice, and never two of them as one. Somebody
    who left it may be listed beside the person they are now: the examiner takes the one the case
    has."""
    rnd = random.Random(seed)  # noqa: S311
    calls = {
        "marcus": ["Marcus Reyes", "M. Reyes", "MARCUS REYES"],
        "elena": ["Elena Reyes", "E. Reyes", "Reyes"],
        "other marcus": ["Marcus Reyes"],
        "ann": ["Ann Lee", "Anne Lee"],
    }
    who: dict[str, str] = {}  # person id -> which of the four
    for _step in range(40):
        device, x = rnd.choice((PHONE1, PHONE2, "dev:item3")), rnd.choice(sorted(calls))
        name = rnd.choice(calls[x])
        if rnd.random() < 0.2:
            if conn.execute(
                "SELECT 1 FROM stipulations WHERE subject_id = ?", (device,)
            ).fetchone():
                _withdraw(conn, device)
            continue
        q, here = phone_users.question(conn, device, name), _people(conn)
        shown = [k.person_id for k in q.people]
        mine = sorted((p for p in shown if who[p] == x), key=lambda p: p not in here)
        assert sum(p in here for p in mine) <= 1
        chosen = mine[0] if mine else phone_users.ANOTHER
        if not q.open and who.get(phone_users.id_for(conn, device, name), x) == x:
            chosen = ""  # nothing is asked, and the name tells who it is
        said = q.answer(chosen, shown)
        pid = _named(conn, device, said.name, person_id=said.person_id, apart_from=said.apart_from)
        assert who.setdefault(pid, x) == x
        assert not chosen or (pid == chosen if mine else pid not in shown)
        if rnd.random() < 0.3:
            _confirmed(conn, pid)
        now = [who[p] for p in _people(conn)]
        assert len(now) == len(set(now)), (now, _people(conn))
        assert _user(conn, device) == pid and not _replayed(conn)


# ---------------------------------------------------------------- another person, always


def _left(conn: sqlite3.Connection) -> str:
    """Petrov was named with nothing confirmed for him, so he left when Webb was. His name was then
    added by hand, and Webb withdrawn: the phone has no user, and the case has a Petrov."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    _named(conn, PHONE1, "Marcus Webb")
    actions.add_person(conn, "Daniel Petrov", EXPERT)
    _withdraw(conn, PHONE1)
    return petrov


def _stayed(conn: sqlite3.Connection) -> str:
    """An account was confirmed for Petrov, so he is in the case, and the phone is Webb's."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    _confirmed(conn, petrov)
    _named(conn, PHONE1, "Marcus Webb")
    return petrov


def _left_with_a_user(conn: sqlite3.Connection) -> str:
    """Only the log still has Petrov, and the phone is Webb's."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    _named(conn, PHONE1, "Marcus Webb")
    return petrov


def _left_the_name(conn: sqlite3.Connection) -> str:
    """The phone's user now is another man of his name."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    _named(conn, PHONE1, "Daniel Petrov", apart_from=[petrov])
    return petrov


EARLIER = [_left, _stayed, _left_with_a_user, _left_the_name]


def _answered(conn: sqlite3.Connection, chosen: str) -> str:
    """Petrov's name stated for the phone, with this answer to who he is, as the page and the
    command line give it; the id recorded."""
    q = phone_users.question(conn, PHONE1, "Daniel Petrov")
    said = q.answer(chosen, [k.person_id for k in q.people])
    return _named(conn, PHONE1, said.name, person_id=said.person_id, apart_from=said.apart_from)


@pytest.mark.parametrize("before", EARLIER)
def test_another_person_is_never_somebody_the_case_has_had(conn, before):
    """Whether he is still in the case or not, the phone's earlier user of that name is shown, and
    "another person" is neither him nor anybody else the case or its log knows (Claude duet on
    #416: his id came back, with what an expert had accepted about him)."""
    petrov = before(conn)
    had = set(phone_users.names_given(conn)) | set(_people(conn))
    q = phone_users.question(conn, PHONE1, "Daniel Petrov")
    shown = [k.person_id for k in q.people]
    assert petrov in shown and len(shown) == 2
    assert q.answer(phone_users.ANOTHER, [p for p in shown if p != petrov]) is None
    third = _answered(conn, phone_users.ANOTHER)
    assert third not in had
    assert (petrov, "confirmed") in [
        (p, status) for p, status in conn.execute("SELECT person_id, status FROM identity_links")
    ] or before is not _stayed
    assert not _replayed(conn)
    # the log says whom the examiner was shown, those who left included
    apart = _log(conn, "stipulation.confirm")[-1]["another_than"]
    assert sorted(x.split(" (")[0] for x in apart) == sorted(k.name for k in q.people)


@pytest.mark.parametrize("before", EARLIER)
def test_the_earlier_user_comes_back_when_the_examiner_chooses_him(conn, before):
    petrov = before(conn)
    assert _answered(conn, petrov) == petrov
    assert _people(conn)[petrov] == "Daniel Petrov"
    assert _whose(conn) == ([("Daniel Petrov", "confirmed")] if before is _stayed else [])
    assert not _replayed(conn)


def test_two_earlier_users_of_one_name_are_told_apart(conn):
    """Both left the case, and nothing but the order they were named in tells one from the other."""
    first = _named(conn, PHONE1, "Daniel Petrov")
    second = _named(conn, PHONE1, "Daniel Petrov", apart_from=[first])
    _named(conn, PHONE1, "Marcus Webb")
    q = phone_users.question(conn, PHONE1, "Daniel Petrov")
    assert [(k.person_id, k.before, k.nth) for k in q.people[1:]] == [
        (second, (PHONE1,), (2, 2)),
        (first, (PHONE1,), (1, 2)),
    ]
    assert [phone_users.which(k) for k in q.people] == [
        "",
        ", the second of 2 of that name",
        ", the first of 2 of that name",
    ]
    assert _answered(conn, first) == first


def test_the_name_alone_brings_back_the_phones_last_user_of_it_and_nobody_else(conn):
    """Nothing is asked while the phone has no user and the case nobody else the name could mean:
    the name tells, as it did."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    _named(conn, PHONE1, "Marcus Webb")
    _withdraw(conn, PHONE1)
    assert not phone_users.question(conn, PHONE1, "Daniel Petrov").open
    assert _named(conn, PHONE1, "Daniel Petrov") == petrov
    assert _named(conn, PHONE2, "Daniel Petrov") != petrov


def test_the_action_itself_never_gives_another_person_an_id_that_was_somebodys(conn):
    """Whoever calls it and whomever they showed: also nobody, or somebody else."""
    seen = {_named(conn, PHONE1, "Daniel Petrov")}
    for apart_from in ([], [], ["person:nobody"], sorted(seen), ()):
        now = _named(conn, PHONE1, "Daniel Petrov", apart_from=apart_from)
        assert now not in seen
        seen.add(now)
    assert not _replayed(conn)


def _sent_hey(name: str) -> tuple[str, dict, ClaimType]:
    answer = {"template_id": "sender", "quoted_text": "hey", "people": [name]}
    return f'{name} sent "hey".', answer, ClaimType.COMMUNICATION


def test_another_name_of_the_withdrawn_user_stays_his(conn, monkeypatch):
    """HAL is Petrov, whose account and name are his. Another Petrov is the phone's user now, so
    what the phone sent is not HAL's (Claude duet on #416), said on the command line."""
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    _confirmed(conn, petrov)
    actions.set_aliases(conn, petrov, ["HAL"], EXPERT)
    _withdraw(conn, PHONE1)
    monkeypatch.setattr(cli.main, "_open", lambda _db: conn)
    of = ["--db", "case.db", "--device", PHONE1, "--person", "Daniel Petrov", "--by", EXPERT]
    assert cli.main.main(["stipulate", *of, "--another-person"]) == 0
    assert _user(conn, PHONE1) != petrov
    assert conn.execute("SELECT person_id, status FROM identity_links").fetchall() == [
        (petrov, "confirmed")
    ]
    assert [(a.person_id, a.alias) for a in aliases.stored(conn)] == [(petrov, "HAL")]
    verdict, _checks, drops = _decided(conn, *_sent_hey("HAL"))
    assert not drops and verdict.verdict is Verdict.CONTRADICTED


def test_a_name_added_by_hand_is_not_the_phones_earlier_user(conn):
    """An expert accepted that Petrov sent it, while he was the phone's user. Then the phone turns
    out to be Webb's and he leaves the case. Whoever the document calls Petrov is added by hand, as
    a person not listed yet: nothing accepted about that user is about them. The claim used to read
    Supported again, with Webb as the phone's user."""
    (record,) = conn.execute(
        "SELECT id, source_id, locator FROM messages WHERE body = 'hey'"
    ).fetchall()
    accepted: set[str] = set()

    def found(made: list[Assumption]) -> list[EvidenceItem]:
        """The message, for each question of the claim: accepted if that very item was."""
        return [
            EvidenceItem(
                id=(eid := evidence_id(a.id, record[0], Stance.SUPPORTS, "hey")),
                assumption_id=a.id,
                record_id=record[0],
                ref=SourceRef(source_id=record[1], locator=record[2]),
                stance=Stance.SUPPORTS,
                quote="hey",
                quote_verified=True,
                rationale="The phone's own account sent it.",
                tier=ProvenanceTier.OBSERVED,
                status=EvidenceStatus.ACCEPTED if eid in accepted else EvidenceStatus.OPEN,
                model_run_id=None,
            )
            for a in made
        ]

    _named(conn, PHONE1, "Ann Lee")
    petrov = _named(conn, PHONE1, "Daniel Petrov")
    said = _sent_hey("PETROV")
    verdict, _checks, _drops = _decided(
        conn, *said, lambda made: (accepted.update(e.id for e in found(made)), found(made))[1]
    )
    assert verdict.verdict is Verdict.SUPPORTED
    _named(conn, PHONE1, "Marcus Webb")
    assert petrov not in _people(conn)
    assert actions.add_person(conn, "Daniel Petrov", EXPERT) != petrov
    verdict, _checks, drops = _decided(conn, *said, found)
    assert not drops and verdict.verdict is Verdict.UNPROVEN
    assert not _replayed(conn)


def test_a_person_added_removed_and_added_again_is_asked_about_anew(conn):
    first = actions.add_person(conn, "ELENA REYES", EXPERT)
    actions.remove_person(conn, first, EXPERT)
    assert actions.add_person(conn, "ELENA REYES", EXPERT) != first
    assert not _replayed(conn)


# ---------------------------------------------------------------- the names of people who left


def test_a_person_who_left_keeps_their_name_where_older_lines_name_them(conn):
    """The checks of the audit on screen still say who they were made for: that person, not the
    next one named, and never a bare id."""
    first = _named(conn, PHONE1, "Ann Lee")
    _named(conn, PHONE1, "Marcus Reyes")
    assert first not in _people(conn)
    assert Names(conn).name(first) == "Ann Lee"
    assert case_names(conn).person(first) == "Ann Lee"
    line = f"{first} = owner accounts of dev:item1"
    shown = re.sub(r"<[^>]+>", "", Names(conn).html(line))
    assert shown.startswith("Ann Lee = owner accounts of ")


def test_somebody_who_was_the_phones_user_is_read_by_name(conn):
    """The model reads "the user of item1" for a phone's user nobody confirmed. Once the phone has
    another user, that would be the wrong person."""
    first = _named(conn, PHONE1, "Ann Lee")
    assert case_names(conn).person(first) == "Ann Lee (the user of item1)"
    _withdraw(conn, PHONE1)
    assert case_names(conn).person(first) == "the user of item1"
    _named(conn, PHONE2, "Kim Vale")
    _confirmed(conn, first)
    _named(conn, PHONE1, "Marcus Reyes")
    assert case_names(conn).person(first) == "Ann Lee"
    assert case_names(conn).people_of(NORTHSTAR) == ["Ann Lee"]


# ---------------------------------------------------------------- any order of statements


@pytest.mark.parametrize("seed", range(12))
def test_whatever_is_stated_in_whatever_order_each_account_stays_with_its_person(conn, seed):
    """A walk of 40 random statements. The test keeps its own list of who is who: a person is what
    the examiner said they were, and every confirmed account, other name and id has to agree."""
    rnd = random.Random(seed)  # noqa: S311
    names = ["Ann Lee", "Bob Ray", "Ann Ray", "BOB RAY", "Cat Moss", "C. Moss", "Lee"]
    phones = [PHONE1, PHONE2, "dev:item3"]
    accounts = [r[0] for r in conn.execute("SELECT id FROM accounts ORDER BY id")]
    was: dict[str, str] = {}  # person id -> the name they last had
    owns: dict[tuple[str, str], str] = {}  # (account, person id) -> confirmed for that name's id
    for _step in range(40):
        device, name = rnd.choice(phones), rnd.choice(names)
        what = rnd.choice(["name", "name", "same", "withdraw", "link", "other name", "unlink"])
        people = _people(conn)
        if what == "name":
            before = dict(conn.execute("SELECT subject_id, person_id FROM stipulations"))
            pid = _named(conn, device, name, rnd.choice([EXPERT, OTHER]))
            if pid in was and before.get(device) != pid:
                # an id seen before is used again only for the same name on the same phone
                assert aliases.key(was[pid]) == aliases.key(name)
            was[pid] = name
        elif what == "same" and people:
            pid = rnd.choice(sorted(people))
            assert _named(conn, device, name, EXPERT, person_id=pid) == pid
            was[pid] = name
        elif what == "withdraw":
            sid = f"stip:device_owner:{device}"
            if conn.execute("SELECT 1 FROM stipulations WHERE id = ?", (sid,)).fetchone():
                _withdraw(conn, device)
        elif what == "link" and people:
            pid, account = rnd.choice(sorted(people)), rnd.choice(accounts)
            _confirmed(conn, pid, account)
            owns[account, pid] = pid
        elif what == "unlink" and owns:
            account, pid = rnd.choice(sorted(owns))
            actions.decide_identity_link(
                conn, link_id(account, pid), IdentityLinkStatus.REJECTED, EXPERT, "No."
            )
            del owns[account, pid]
        elif what == "other name" and people:
            try:
                other = f"HAL{len(was)}"
                actions.set_aliases(conn, rnd.choice(sorted(people)), [other], EXPERT)
            except ReviewError:
                pass  # it would also match somebody
        held = set(
            conn.execute(
                "SELECT account_id, person_id FROM identity_links WHERE status = 'confirmed'"
            )
        )
        assert held == set(owns)
        now = _people(conn)
        assert {pid: was[pid] for pid in now} == now
        assert _replayed(conn) == []

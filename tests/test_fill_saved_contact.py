"""A number or an e-mail address a phone's contact list saves under a name: the closed list of
sentences code reads (core/audit/saved_contact.py) when the case holds no account with it. The
check passes only on a contact row with exactly that name and that number or address on that
phone; it never fails, and the claim always waits for an examiner. Everything is invented; the
model is scripted and gives nothing."""

from __future__ import annotations

import json

import pytest

from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import TemplateAssumptionBuilder, parse_params
from core.audit.checks import CHECKS, run_checks
from core.contracts import CheckOutcome, Claim, ClaimStatus, ClaimType
from tests.fake_model import FakeModel
from tests.test_fill_absence import DRAFT, _open, base, conn  # noqa: F401

PASS, OPEN = CheckOutcome.PASS, CheckOutcome.INCONCLUSIVE
KAY, MAIL, SECOND = "(919) 555-0142", "kay.r@example.com", "(910) 555-0177"
P = "The TARGET PHONE"


@pytest.fixture
def phone(conn):  # noqa: F811
    (sid,) = conn.execute("SELECT source_id FROM devices WHERE id = 'dev:item1'").fetchone()
    for i, (name, ident) in enumerate(
        [("Kay R", KAY), ("Kay R", MAIL), ("Kay R", SECOND), ("Lou", "(919) 555-0143"),
         ("Kay R Inc.", "(919) 555-0188"), ("Blank", "")]
    ):  # fmt: skip
        conn.execute(
            "INSERT INTO contacts (id, source_id, locator, device_id, name, identifier)"
            " VALUES (?, ?, ?, 'dev:item1', ?, ?)",
            (f"contact:t{i}", sid, f"t{i}", name, ident),
        )
    return conn


def made(conn, text, kind=ClaimType.IDENTITY, answer=()):  # noqa: F811
    filler = LocalAssumptionFiller(
        FakeModel(json.dumps({"assumptions": list(answer)})), conn, template=DRAFT
    )
    c = Claim(id="X1", paragraph_id="para:abs", text=text, claim_type=kind,
              status=ClaimStatus.ACCEPTED)  # fmt: skip
    return TemplateAssumptionBuilder(filler).build(c), filler


def outcomes(conn, rows):  # noqa: F811
    return [r.outcome for a in rows for r in run_checks(a, conn)]


@pytest.mark.parametrize(
    "text",
    [
        f'{P} saves {KAY} under the name "Kay R."',
        f'{P} saved the phone number {KAY} as "Kay R".',
        f"{P}'s contacts list saves {KAY} under the name “Kay R.”",
        f'{P}\'s contact list lists the mobile number {KAY} for "Kay R."',
        f'{P}\'s address book stores the e-mail address {MAIL} for the contact "Kay R".',
        f'{KAY} is saved in {P[0].lower() + P[1:]} under the name "Kay R."',
        f'The number {KAY} was saved as "Kay R" in the contacts of the TARGET PHONE.',
        f'{KAY} is listed in the contact list of the TARGET PHONE under "Kay R".',
        f'{P} has a contact named "Kay R" with the number {KAY}.',
        f'{P} contains a contact entry saved as "Kay R" with the phone number {KAY}.',
        f'{P}\'s contact entry for "Kay R" lists the number {KAY}.',
        f'"Kay R" is saved in the TARGET PHONE\'s contacts with the number {KAY}.',
    ],
)
def test_a_saved_number_or_address_is_read_and_found(phone, text):
    (a,), filler = made(phone, text)
    assert a.template_id == "contact_entry" and a.is_core, filler.drops
    assert a.params.device_ids == ("dev:item1",) and a.params.quoted_text == "Kay R"
    assert a.params.handles in {(KAY,), (MAIL,)} and not a.params.account_ids
    assert outcomes(phone, [a]) == [PASS]


def test_each_number_is_its_own_row(phone):
    rows, _ = made(
        phone, f'{P}\'s contacts list stores two numbers, {KAY} and {SECOND}, for "Kay R."'
    )
    assert [a.params.handles for a in rows] == [(KAY,), (SECOND,)]
    assert outcomes(phone, rows) == [PASS, PASS]


def test_one_entry_with_two_values_keeps_an_event_for_the_examiner(phone):
    # the case keeps one row for each value, so that one entry holds both is read by no check
    rows, _ = made(
        phone,
        f'{P}\'s contact entry saved as "Kay R" lists both the email address {MAIL} and the'
        f" mobile number {KAY}.",
    )
    assert [a.template_id for a in rows] == ["contact_entry", "contact_entry", "event"]
    assert all(a.is_core for a in rows)
    assert outcomes(phone, rows) == [PASS, PASS]


@pytest.mark.parametrize(
    "text",
    [
        f'{P} saves (919) 555-0143 under the name "Kay R."',  # Lou's number
        f'{P} saves (919) 555-0199 under the name "Kay R."',  # on no contact
        f'{P} saves {KAY} under the name "Kay".',  # part of the name
        f'{P} saves {KAY} under the name "kay r".',
        f'{P} saves the e-mail address kayr@example.com under the name "Kay R".',  # another one
    ],
)
def test_another_number_name_or_address_is_never_found_and_never_fails(phone, text):
    rows, filler = made(phone, text)
    assert rows, filler.drops
    assert outcomes(phone, rows) == [OPEN]


@pytest.mark.parametrize(
    ("saved", "found"),
    [("+1 919-555-0142", True), ("19195550142", True), ("9195550142", True),
     ("+44 919 555 0142", False), ("+9195550142", False), ("555-0142", False),
     ("+1 919-555-0142 x3", False)],
)  # fmt: skip
def test_a_number_is_found_with_or_without_its_plus_one(phone, saved, found):
    phone.execute("UPDATE contacts SET identifier = ? WHERE identifier = ?", (saved, KAY))
    (a,), _ = made(phone, f'{P} saves {KAY} under the name "Kay R."')
    assert outcomes(phone, [a]) == [PASS if found else OPEN]


def test_a_contact_the_source_files_under_another_phone_is_not_found(phone):
    phone.execute(
        "INSERT INTO devices (id, source_id, locator, label) SELECT 'dev:other', source_id, 'x',"
        " 'Item 9' FROM devices WHERE id = 'dev:item1'"
    )
    (a,), _ = made(phone, f'{P} saves {KAY} under the name "Kay R."')
    assert outcomes(phone, [a]) == [PASS]
    phone.execute("UPDATE contacts SET device_id = 'dev:other' WHERE id LIKE 'contact:t%'")
    assert outcomes(phone, [a]) == [OPEN]


def test_a_name_that_ends_in_a_period_keeps_it_when_the_phone_saves_it_so(phone):
    (a,), _ = made(phone, f'{P} saves (919) 555-0188 under the name "Kay R Inc."')
    assert a.params.quoted_text == "Kay R Inc."
    assert outcomes(phone, [a]) == [PASS]


@pytest.mark.parametrize(
    "text",
    [
        f'{P}\'s Telegram contacts list {KAY} for "Kay R."',  # an app's own list
        f'{P} never saved {KAY} under the name "Kay R."',
        f'{P} does not list {KAY} under "Kay R."',
        f'{P} saves SUBJECT-2\'s number, {KAY}, under the name "Kay R."',
        f'{P} saves {KAY} under the name "Kay R" and called it daily.',
        f'In March 2026, {P} saved {KAY} under the name "Kay R."',
        f'{P} no longer saves {KAY} under the name "Kay R."',
        f'{P} saves only {KAY} under the name "Kay R."',
        f"{P} saves {KAY} under the name Kay R.",
        f'{P} saves two numbers, {KAY}, for "Kay R."',
        f'{P} saves {KAY} under the names "Kay R" and "Lou."',
        f'PETROV saved {KAY} under the name "Kay R."',
        f'The phone saves {KAY} under the name "Kay R."',
        f'{P} saves "Kay R" for "Lou."',
    ],
)
def test_other_wordings_are_not_read(phone, text):
    rows, _ = made(phone, text)
    assert not rows


@pytest.mark.parametrize("kind", [ClaimType.COMMUNICATION, ClaimType.TIMING, ClaimType.COUNT])
def test_only_an_identity_claim_is_read_so_the_check_never_supports_one_alone(phone, kind):
    rows, _ = made(phone, f'{P} saves {KAY} under the name "Kay R."', kind)
    assert not [a for a in rows if a.template_id == "contact_entry"]


def test_a_model_never_gives_the_number_as_a_handle(phone):
    item = {"template_id": "contact_entry", "is_core": True, "phones": ["TARGET PHONE"],
            "quoted_text": "Kay R", "handles": [KAY], "people": [], "accounts": [],
            "channels": [], "window": None, "count": None}  # fmt: skip
    rows, _ = made(phone, f'{P} still saves {KAY} under the name "Kay R."', answer=[item])
    assert not rows


def test_the_template_takes_one_account_or_one_handle():
    ok = {"device_ids": ["d"], "quoted_text": "x"}
    assert parse_params("contact_entry", {**ok, "handles": [KAY]}).handles == (KAY,)
    assert parse_params("contact_entry", {**ok, "account_ids": ["a"]}).account_ids == ("a",)
    for bad in ({}, {"handles": [KAY, SECOND]}, {"handles": [KAY], "account_ids": ["a"]}):
        with pytest.raises(ValueError):
            parse_params("contact_entry", {**ok, **bad})


def test_a_number_that_is_an_account_of_the_case_keeps_the_accounts_own_row(phone):
    (number,) = phone.execute(
        "SELECT identifier FROM accounts WHERE identifier LIKE '+1%' ORDER BY id LIMIT 1"
    ).fetchone()
    assert not made(phone, f'{P} saves {number} under the name "Kay R."')[0]


def test_a_blank_contact_value_never_matches(phone):
    (a,), _ = made(phone, f'{P} saves {KAY} under the name "Blank".')
    p = a.params.model_copy(update={"handles": ("--",)})
    assert outcomes(phone, [a.model_copy(update={"params": p})]) == [OPEN]


def test_the_check_says_its_version():
    assert CHECKS["contact"].version == "1.1.0"

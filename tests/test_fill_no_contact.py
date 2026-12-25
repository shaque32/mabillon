"""No contact of any kind between a phone and one other party: the closed list of sentences code
reads (core/audit/no_contact.py). Such a claim can fail on a record that contradicts it and never
passes on code alone. Every number and message is invented; the model is scripted."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from core.audit.checks import run_checks
from core.contracts import CheckOutcome
from tests.test_fill_absence import (  # noqa: F401  (base and conn are fixtures)
    JAKE,
    MARC_WA,
    PETROV,
    REYES,
    P,
    _open,
    acc,
    base,
    build,
    conn,
    full_extraction,
)

NUM = "(212) 555-0144"
FAIL = CheckOutcome.FAIL
MARCH = (datetime(2026, 3, 1, 5, tzinfo=UTC), datetime(2026, 4, 1, 3, 59, 59, 999999, tzinfo=UTC))


def made(conn, text):  # noqa: F811
    """Every core row for the claim; the model named the number on one app and no time."""
    rows, filler = build(conn, text, P(accounts=[acc(NUM, "Phone")], phones=["TARGET PHONE"]))
    return rows, filler


@pytest.mark.parametrize(
    "text",
    [
        f"The TARGET PHONE had no communication of any kind with {NUM} on March 14, 2026.",
        f"The TARGET PHONE had no contact whatsoever with {NUM} on March 14, 2026.",
        f"On March 14, 2026, the TARGET PHONE had no contact by any means with {NUM}.",
        f"There was no contact of any kind between the TARGET PHONE and {NUM} on March 14, 2026.",
        f"There were no communications between the TARGET PHONE and {NUM} on March 14, 2026.",
        f"The TARGET PHONE and {NUM} had no contact at all on March 14, 2026.",
        f"The TARGET PHONE did not communicate with {NUM} on March 14, 2026.",
        f"The TARGET PHONE's records show no communication with {NUM} on March 14, 2026.",
        "The TARGET PHONE contains no record of any communication with (212) 555-0144 on"
        " March 14, 2026.",
    ],
)
def test_no_contact_of_any_kind_fails_on_the_call_and_the_texts(conn, text):  # noqa: F811
    (a,), filler = made(conn, text)
    p = a.params
    assert p.person_ids == (PETROV,) and p.account_ids == tuple(JAKE), filler.drops
    assert p.device_ids == ("dev:item1",) and p.channels == ()
    assert [r.outcome for r in run_checks(a, conn)] == [FAIL]


@pytest.fixture
def one_phone(conn):  # noqa: F811
    conn.execute("DELETE FROM devices WHERE id = 'dev:item2'")
    return conn


@pytest.mark.parametrize(
    "text",
    [
        f"PETROV had no contact of any sort with {NUM} on March 14, 2026.",
        f"The extraction holds no communication between PETROV and {NUM} on March 14, 2026.",
    ],
)
def test_the_owner_is_read_for_the_phone_only_on_the_cases_one_phone(conn, text):  # noqa: F811
    prop = P(accounts=[acc(NUM, "Phone")])
    assert not build(conn, text, prop)[0]  # which phone, on a case of two, is not known
    conn.execute("DELETE FROM devices WHERE id = 'dev:item2'")
    (a,), filler = build(conn, text, prop)
    assert a.params.person_ids == (PETROV,) and a.params.device_ids == ("dev:item1",), filler.drops
    assert [r.outcome for r in run_checks(a, conn)] == [FAIL]


@pytest.mark.parametrize(
    ("period", "start", "end"),
    [
        ("in March 2026", *MARCH),
        ("during March 2026", *MARCH),
        ("throughout March 2026", *MARCH),
        ("during the month of March 2026", *MARCH),
        ("in 2026", datetime(2026, 1, 1, 5, tzinfo=UTC),
         datetime(2027, 1, 1, 4, 59, 59, 999999, tzinfo=UTC)),
        ("from March 1 through March 31, 2026", *MARCH),
        ("between March 1, 2026 and March 31, 2026", *MARCH),
    ],
)  # fmt: skip
def test_a_whole_month_or_year_is_read(conn, period, start, end):  # noqa: F811
    text = f"There was no contact between the TARGET PHONE and {NUM} {period}."
    (a,), filler = made(conn, text)
    assert (a.params.window.start_utc, a.params.window.end_utc) == (start, end), filler.drops
    assert [r.outcome for r in run_checks(a, conn)] == [FAIL]


def test_an_app_named_scopes_the_absence(one_phone):
    conn = one_phone  # noqa: F811
    text = f"The extraction holds no SMS communication between PETROV and {NUM} in March 2026."
    rows, _ = made(conn, text)
    assert not rows  # "SMS" may be stored as something else: left to the reader that knows it
    text = "The extraction holds no WhatsApp communication between PETROV and REYES in March 2026."
    (a,), filler = build(conn, text, P(people=["PETROV"]))
    assert a.params.channels == ("WhatsApp",), filler.drops
    assert set(a.params.person_ids) == {PETROV, REYES}


def test_a_display_name_on_the_named_app_is_the_other_side(one_phone):
    text = (
        'The extraction holds no WhatsApp communication between PETROV and "Marc Garage" in 2026.'
    )
    (a,), filler = build(one_phone, text, P(people=["PETROV"], handles=["Marc Garage"]))
    p = a.params
    assert p.person_ids == (PETROV,) and MARC_WA in p.account_ids, filler.drops
    assert {i.rsplit(":", 1)[1] for i in p.account_ids} == {"12125550122@s.whatsapp.net"}
    assert p.channels == ("WhatsApp",) and p.device_ids == ("dev:item1",)
    assert [r.outcome for r in run_checks(a, one_phone)] == [FAIL]


def test_a_display_name_on_no_app_or_two_accounts_is_refused(one_phone):
    prop = P(people=["PETROV"], handles=["Marc Garage"])
    text = 'The extraction holds no{} communication between PETROV and "Marc Garage" in 2026.'
    assert not build(one_phone, text.format(""), prop)[0]
    one_phone.execute(
        "INSERT INTO accounts VALUES ('a:2', 'item1', 'x', NULL, 'WhatsApp', '12125550177@s."
        "whatsapp.net', 'Marc Garage')"
    )
    assert not build(one_phone, text.format(" WhatsApp"), prop)[0]


def test_no_record_found_never_supports_it(conn):  # noqa: F811
    # A core event no check reads stays beside the row: finding none waits for an examiner.
    from core.audit.assumption_filler import LocalAssumptionFiller
    from core.audit.assumptions import TemplateAssumptionBuilder
    from core.contracts import Claim, ClaimStatus, ClaimType
    from tests.fake_model import FakeModel

    full_extraction(conn)
    text = f"The TARGET PHONE had no contact of any kind with {NUM} on March 13, 2026."
    f = LocalAssumptionFiller(FakeModel('{"assumptions": []}'), conn, template="{claim}{paragraph}"
                              "{templates}{channels}")  # fmt: skip
    rows = TemplateAssumptionBuilder(f).build(
        Claim(id="X1", paragraph_id="p", text=text, claim_type=ClaimType.ABSENCE,
              status=ClaimStatus.ACCEPTED))  # fmt: skip
    assert [(a.template_id, a.is_core) for a in rows] == [("no_contact", True), ("event", True)]


@pytest.mark.parametrize(
    "text",
    [
        f"The TARGET PHONE had no contact of any kind with {NUM} about the car in March 2026.",
        f"The TARGET PHONE had no other contact of any kind with {NUM} on March 14, 2026.",
        f"The TARGET PHONE had no further communication with {NUM} in March 2026.",
        f"The TARGET PHONE and {NUM} communicated only by WhatsApp on March 14, 2026.",
        f"The TARGET PHONE had no contact of any kind with {NUM} or REYES on March 14, 2026.",
        f"The TARGET PHONE had no contact with {NUM} in March 2026 or April 2026.",
        f"The TARGET PHONE had no contact with {NUM} in early March 2026.",
        f"The TARGET PHONE had no contact with {NUM} in March.",
        f"The TARGET PHONE had no direct communication with {NUM} in March 2026.",
        f"The TARGET PHONE had no known communication of any kind with {NUM} in March 2026.",
        f"The TARGET PHONE had no contact of any kind with {NUM} except on March 14, 2026.",
        f"The TARGET PHONE never contacted {NUM} in March 2026.",
        "The TARGET PHONE had no contact of any kind with anyone in March 2026.",
    ],
)
def test_other_wordings_stay_refused(conn, text):  # noqa: F811
    rows, _ = made(conn, text)
    assert not rows


def _listed_days() -> list[str]:
    """Every claim over a list of days or periods that tests/test_fill_absence.py refuses."""
    from tests import test_fill_absence as t

    marks = [
        *t.test_an_absence_on_a_list_of_days_is_refused.pytestmark,
        *t.test_a_list_of_days_is_refused_when_the_model_names_both_sides.pytestmark,
    ]
    return [c for m in marks for c in m.args[1]]


def test_a_list_of_days_is_refused_with_no_answer_from_the_model(one_phone):
    claims = _listed_days()
    assert len(claims) > 60
    for text in claims:
        assert not build(one_phone, text, P(people=["REYES"]))[0], text

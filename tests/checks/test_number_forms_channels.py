"""A party's number in another spelling or form is read on a named channel the way the party's
own rows are (overseer grid on #323 ecb575b): a message that may be on the service the claim
names (`channel_maybe`) holds the absence and the "at most" count open from any other spelling
exactly as it does from the linked account. No spelling is read as the party's own (the fold
is dropped for v6), so none ever fails either. Built from parts: every stored service, every
channel list, three "+1"/bare and six other spellings of one invented number."""

import itertools

import pytest

from tests.checks.helpers import check
from tests.checks.test_number_forms import APRIL, OWNER, Y, build

OWN = "a:own"
LINKED = "a:y"  # the account `build` links to Y, "+19195550102"
TS = "2026-04-05T16:00:00Z"
PLAIN = ["9195550102", "+1 (919) 555-0102", "19195550102"]  # held since the fold went
HELD = [
    "9195550102,,1",
    "tel:+19195550102",
    "+19195550102;ext=4",
    "919/555/0102",
    "5550102",
    "sip:+19195550102@carrier.example",
]
SERVICES = ["sms", "mms", "rcs", "imessage", None]
CHANNELS = [[], ["sms"], ["imessage"], ["mms"], ["Native Messages"], ["sms", "imessage"]]


def _outcomes(ident: str | None, service: str | None, channels: list[str]) -> tuple[str, str]:
    """The absence and the "at most 0" message count over one April 5 message to the owner,
    written by the linked account (ident None) or by an account spelled `ident`."""
    conn = build("Native Messages", "9195550103")  # its own row is another number: passes alone
    sender = LINKED
    if ident is not None:
        conn.execute(
            "INSERT INTO accounts VALUES ('a:f', 'p1', 'x', NULL, 'Native Messages', ?, NULL)",
            (ident,),
        )
        sender = "a:f"
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('m:f', 'p1', 'x', 't1', ?, 'unknown', ?, 'ok')",
        (sender, TS),
    )
    conn.execute(
        "INSERT INTO message_recipients (message_id, account_id) VALUES ('m:f', ?)", (OWN,)
    )
    if service:
        conn.execute("INSERT INTO message_services VALUES ('m:f', ?, ?)", (service, service))
    base = dict(person_ids=[OWNER, Y], window=APRIL, channels=channels)
    absence = check(conn, "no_contact", **base).outcome.value
    count = check(
        conn, "message_count", device_ids=["dev:p1"], expected_count=0, count_op="le", **base
    ).outcome.value
    return absence, count


@pytest.mark.parametrize(
    ("service", "channels"),
    list(itertools.product(SERVICES, CHANNELS)),
    ids=lambda v: str(v),
)
def test_a_number_form_is_read_on_the_channels_as_the_linked_account_is(service, channels):
    linked = _outcomes(None, service, channels)
    for ident in PLAIN + HELD:
        got = _outcomes(ident, service, channels)
        for name, ref, out in zip(("absence", "count<=0"), linked, got, strict=True):
            assert not (out == "pass" and ref != "pass"), (ident, name, ref, out)
            assert out != "fail", (ident, name, ref, out)


def test_an_sms_from_a_held_form_holds_an_sms_absence_open():
    # the overseer's first wrong PASS: "no SMS with Y" over an SMS from tel:+19195550102
    absence, count = _outcomes("tel:+19195550102", "sms", ["sms"])
    assert absence == "inconclusive"
    assert count == "inconclusive"

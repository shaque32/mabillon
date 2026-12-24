"""core/claims/safe_type.py: a claim that rests on something off the phone keeps no type that code
checks alone may settle. The sentences are synthetic, in the shapes the re-test of 2026-12-24
found."""

import json
from datetime import UTC, datetime

import pytest

from core.audit import rules
from core.audit.invariants import CODE_SUPPORT_TYPES
from core.claims.propose import PROPOSE_ACTION, load_paragraphs, propose_claims
from core.claims.safe_type import rests_outside
from core.contracts import ClaimType
from tests.test_claims_left_out import _case, _claim

C, T, N = ClaimType.COMMUNICATION, ClaimType.TIMING, ClaimType.COUNT


def test_the_types_read_are_the_ones_the_verdict_rules_let_code_settle() -> None:
    assert CODE_SUPPORT_TYPES == rules._CODE_MAY_SUPPORT


@pytest.mark.parametrize(
    ("text", "kind", "to"),
    [
        # dated by an event no phone records
        ("The 10:51 PM message was sent about half an hour before the assault.", T, "event"),
        ("The 5:02 p.m. call was less than an hour after PETROV's release.", T, "event"),
        ("On the night of the YARD THEFT, REYES sent PETROV 4 messages.", N, "event"),
        ('At 6:03 a.m., the morning after the thefts, REYES wrote, "ok".', C, "event"),
        ("REYES called PETROV within ten minutes of the YARD THEFT.", T, "event"),
        ("The last call from Item 1 before the search was placed at 6:02 a.m.", T, "event"),
        ("Five of the calls took place during the theft window.", N, "event"),
        ("PETROV called REYES the day REYES was shot.", C, "event"),
        ("PETROV texted REYES as the officers arrived.", C, "event"),
        ('The Monday after the RAID, REYES wrote "ok" to PETROV.', C, "event"),
        # a tower or a place
        ("During the 1:12 a.m. call, Item 1 used sector 2 of cell site K-14.", C, "event"),
        ("Item 2 was within approximately 40 meters of the ramp from 20:31 to 20:44.", T, "event"),
        ("The location records of Item 2 begin on February 9, 2026.", T, "event"),
        # not a record at all
        ("Four pistols were taken from the lockers.", N, "event"),
        ("The three phones were seized on April 8, 2025.", T, "event"),
        ("The posted video shows at least nine watches on a bed.", N, "event"),
        ("Officers stopped a white van at 3:10 p.m. on May 4, 2026.", T, "event"),
        ("The affiant reviewed all 2,318 image files.", N, "event"),
        ("According to CS-1, PETROV called REYES on March 3, 2026.", C, "event"),
        # what a message meant, or said in words not its own
        ("On May 4, 2026, REYES asked PETROV by text to move the motors.", C, "content_meaning"),
        ("PETROV agreed to REYES's request.", C, "content_meaning"),
        ("REYES texted PETROV that the staff had gone.", C, "content_meaning"),
        ('REYES asked PETROV to hold "the 6 pieces" until Tuesday.', C, "content_meaning"),
        ("They exchanged messages about the lot on July 6, 2026.", C, "content_meaning"),
        # who someone is, or who runs whom
        ('The number (555) 555-0193 is saved in Item 1 as "Shay Work."', C, "identity"),
        ('REYES\'s sister wrote to REYES "he dropped it off".', C, "identity"),
        ("Item 1 shows the DRIVER's Telegram account under two names.", N, "identity"),
        ('PETROV sent HAL to "the unit on pulaski".', C, "role"),
    ],
)
def test_a_claim_that_rests_on_something_off_the_phone_is_moved(text, kind, to) -> None:
    moved = rests_outside(text, kind)
    assert moved is not None and moved[0].value == to
    assert moved[1].casefold() in " ".join(text.split()).casefold()  # the claim's own words


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ('On March 2, 2026, at 2:11 p.m., CS-1 texted PETROV "u good for 20 today?"', C),
        ("Item 1 placed a call to +1 (212) 555-0122 at 5:02 p.m. on March 11, 2026.", C),
        ("PETROV called REYES within two minutes of the 9:05 p.m. message.", T),
        ("REYES replied one minute after the unanswered call.", T),
        ("The call after March 3, 2026 lasted about four minutes.", T),
        ("REYES called PETROV after he texted PASHA at 9:05 p.m.", T),
        ("From March 1 through March 7, 2026, Item 1 recorded 9 calls with REYES.", N),
        ("Between March 1 and March 15, 2026, they exchanged 63 text messages.", N),
        ("Of the 31 calls between them after March 3, 2026, 22 were placed by Item 1.", N),
        ('HAL warned the DRIVER by text message to "stay off the phone till tuesday".', C),
        ('PETROV wrote to REYES, "we met before the robbery, he agreed".', C),  # a message's words
        ("The user of Item 1 sent 14 messages to PASHA on March 5, 2026.", N),  # the phone's user
        ("In the hour after the clocks went back, REYES sent PETROV two texts.", N),
    ],
)
def test_a_claim_about_the_phones_records_keeps_its_type(text, kind) -> None:
    assert rests_outside(text, kind) is None


def test_a_claim_is_only_ever_moved_away_from_what_code_can_settle() -> None:
    texts = ["REYES met PETROV before the raid.", "REYES sent PETROV 4 messages.", "x"]
    for kind in ClaimType:
        for text in texts:
            moved = rests_outside(text, kind)
            if kind not in CODE_SUPPORT_TYPES:
                assert moved is None
            elif moved is not None:
                assert moved[0] not in CODE_SUPPORT_TYPES


def test_proposing_stores_the_safe_type_and_logs_the_models_own(tmp_path) -> None:
    text = "REYES called PETROV at 9:05 p.m., an hour before the raid."
    conn, ex = _case(
        tmp_path, [_claim(text, "REYES called PETROV", "timing")], []
    )  # the paragraph does not write "raid": only the type is under test here
    (c,) = propose_claims(conn, ex, load_paragraphs(conn), lambda: datetime.now(UTC)).claims
    row = conn.execute("SELECT text, claim_type FROM claims").fetchone()
    assert tuple(row) == (text, "event")
    (payload,) = conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = ?", (PROPOSE_ACTION,)
    ).fetchone()
    assert json.loads(payload)["retyped"] == [
        {"claim_id": c.id, "from": "timing", "to": "event", "words": "before the raid"}
    ]
    (raw,) = conn.execute("SELECT raw_output FROM model_calls ORDER BY seq LIMIT 1").fetchone()
    assert json.loads(raw)["claims"][0]["claim_type"] == "timing"  # the model's answer stays

"""A weekday, a time zone or an app word the claim writes outside the kept window, which no
row reads, keeps the claim's event (filler 22; validation overseer real-path probe on 162406d,
#312). Built as tests/test_call_direction_words.py builds case03: the call claims get one time
row on DIAZ's incoming call at 23:39 EDT on Monday, March 9, 2026; the message claims get a
sender row and a time row on ORLOV's text of Saturday, March 7, 2026. Synthetic data only."""

import json

import pytest

from core.contracts import Verdict
from eval import run_pipeline as rp
from tests.test_call_direction_words import _AT, BOTH, ROOT, _audit, _row

Q = "can u open the bay early tmrw, got 3 to drop"
_DAY = {"as_written": "On March 7, 2026", "start": "2026-03-07T00:00", "end": "2026-03-07T23:59",
        "zone": "phone"}  # fmt: skip
TEXTED = [
    _row("sender", people=["ORLOV"], channels=["SMS"], quoted_text=Q),
    _row("record_time", people=["ORLOV", "DIAZ"], channels=["SMS"], quoted_text=Q, window=_DAY),
]
HELD_CALLS = {
    "WEEKDAY_WRONG": f"ORLOV and DIAZ spoke by phone {_AT}, a Friday.",
    "WEEKDAY_NIGHT": f"ORLOV and DIAZ spoke by phone on a Sunday night, {_AT}.",
    # the right weekday, but no row reads it
    "WEEKDAY_AFTER": f"ORLOV and DIAZ spoke by phone {_AT}, a Monday.",
    "ZONE_NAME_AFTER_DATE": f"ORLOV and DIAZ spoke by phone {_AT} Pacific time.",
    "ZONE_SAME_UNREAD": f"ORLOV and DIAZ spoke by phone {_AT} Eastern time.",
    "MESSAGING_APP": f"ORLOV and DIAZ had a messaging app call {_AT}.",
    "APP_CALL": f"ORLOV and DIAZ had an app call {_AT}.",
    # a lone zone word `written_zone` does not read, whatever follows it (overseer probe run 9)
    "LONE_PACIFIC": f"ORLOV and DIAZ spoke by phone {_AT}, Pacific.",
    "LONE_PACIFIC_ZONE": f"ORLOV and DIAZ spoke by phone {_AT} in the Pacific zone.",
    "LONE_MOUNTAIN": f"ORLOV and DIAZ spoke by phone {_AT} Mountain.",
    "LONE_CENTRAL": f"ORLOV and DIAZ spoke by phone {_AT}, Central.",
    "LONE_LOCAL": f"ORLOV and DIAZ spoke by phone {_AT}, local time.",
    "LONE_PT": f"ORLOV and DIAZ spoke by phone {_AT}, pt.",
}
HELD_TEXTS = {
    "TEXT_WEEKDAY_WRONG": f'On March 7, 2026, a Friday, ORLOV texted DIAZ "{Q}".',
    "TEXT_ZONE_UNREAD": f'On March 7, 2026 Pacific time, ORLOV texted DIAZ "{Q}".',
}
KEPT = {
    # "(UTC)" right after the date is read: the range is in UTC, and Call Log!8 is there
    "ZONE_READ": (f"ORLOV and DIAZ spoke by phone {_AT} (UTC).", BOTH),
    "PLAIN_CALL": (f"ORLOV and DIAZ spoke by phone {_AT}.", BOTH),
    # a lone region word naming the zone the window was read in (Eastern, as a13 D122 writes
    # "8:41 a.m. Eastern") says nothing the rows do not read
    "LONE_SAME_ZONE": (f"ORLOV and DIAZ spoke by phone {_AT}, Eastern.", BOTH),
    "TEXT_PLAIN": (f'On March 7, 2026, ORLOV texted DIAZ "{Q}".', TEXTED),
    # a weekday right before its date is checked against it (`weekday_mismatch`)
    "TEXT_WEEKDAY_BEFORE_DATE": (f'On Saturday, March 7, 2026, ORLOV texted DIAZ "{Q}".', TEXTED),
}


@pytest.fixture(scope="module")
def case03(tmp_path_factory):
    out = tmp_path_factory.mktemp("case03")
    gold = {
        json.loads(line)["claim_id"]: json.loads(line)
        for line in (ROOT / "eval/gold/case03/gold.jsonl").read_text("utf-8").splitlines()
    }
    texts = {**HELD_CALLS, **HELD_TEXTS, **{k: v for k, (v, _) in KEPT.items()}}
    path = out / "gold.jsonl"
    path.write_text(
        "".join(
            json.dumps({**gold["C03" if "TEXT" in k else "C04"], "claim_id": k, "text": v}) + "\n"
            for k, v in texts.items()
        ),
        "utf-8",
    )
    saved = rp.gold_path
    rp.gold_path = lambda case: path
    try:
        conn = rp.build_case("case03", out / "case03.db")
    finally:
        rp.gold_path = saved
    yield conn
    conn.close()


@pytest.mark.parametrize("claim_id", sorted(HELD_CALLS) + sorted(HELD_TEXTS))
def test_a_weekday_zone_or_app_word_no_row_reads_keeps_the_event(case03, claim_id):
    answer = TEXTED if claim_id in HELD_TEXTS else BOTH
    made, _, decision = _audit(case03, claim_id, answer)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize("claim_id", sorted(KEPT))
def test_a_read_zone_or_a_weekday_before_its_date_still_passes(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, KEPT[claim_id][1])
    assert not [a for a in made if a.template_id == "event"], [a.text for a in made]
    assert decision.verdict is Verdict.SUPPORTED


def test_no_zone_is_read_inside_another_word():
    from core.audit.assumption_filler import _ZONE_WORD_RE

    text = "at least five messages between SUBJECT-1 and SUBJECT-3"
    assert not list(_ZONE_WORD_RE.finditer(text))


def test_a_lone_region_word_passes_only_when_every_window_is_in_that_zone():
    from core.audit.assumption_filler import _weekday_zone_app_words

    bare = "SUBJECT-1 wrote at 8:41 a.m. Eastern"
    eastern = {"tz:America/New_York"}
    assert _weekday_zone_app_words(bare, bare, eastern) == []
    assert _weekday_zone_app_words(bare, bare, {"tz:America/Chicago"}) == ["eastern"]
    assert _weekday_zone_app_words(bare, bare, eastern | {"tz:America/Chicago"}) == ["eastern"]
    assert _weekday_zone_app_words(bare, bare, set()) == ["eastern"]
    # "standard", "daylight", "zone" and "local" name no one zone: always held
    local = "SUBJECT-1 wrote at 8:41 a.m. local"
    assert _weekday_zone_app_words(local, local, eastern) == ["local"]

"""A weekday, a time zone or an app word the claim writes outside the kept window, which no
row reads, keeps the claim's event (filler 24; validation overseer real-path probe on 162406d,
#312). Built as tests/test_call_direction_words.py builds case03: the call claims get one time
row on DIAZ's incoming call at 23:39 EDT on Monday, March 9, 2026; the message claims get a
sender row and a time row on ORLOV's text of Saturday, March 7, 2026. Synthetic data only."""

import json

import pytest

from core.contracts import Verdict
from eval import run_pipeline as rp
from tests.test_call_direction_words import _AT, BOTH, DRAFT, ROOT, _audit, _row

Q = "can u open the bay early tmrw, got 3 to drop"
_DAY = {"as_written": "On March 7, 2026", "start": "2026-03-07T00:00", "end": "2026-03-07T23:59",
        "zone": "phone"}  # fmt: skip
TEXTED = [
    _row("sender", people=["ORLOV"], channels=["SMS"], quoted_text=Q),
    _row("record_time", people=["ORLOV", "DIAZ"], channels=["SMS"], quoted_text=Q, window=_DAY),
]
# Claude duet on a17aa71: a weekday_date row checks only the weekday inside its quote, never
# one the claim writes outside it (case03: DIAZ's Telegram "lot on varick, sunday 9pm" of
# Friday, March 20, 2026, pointing to Sunday, March 22)
V = "lot on varick, sunday 9pm"
_MAR20 = {"as_written": "On March 20, 2026", "start": "2026-03-20T00:00",
          "end": "2026-03-20T23:59", "zone": "phone"}  # fmt: skip
_MAR22 = {"as_written": "Sunday, March 22, 2026", "start": "2026-03-22T00:00",
          "end": "2026-03-22T23:59", "zone": "phone"}  # fmt: skip
VARICK = [
    _row("sender", people=["DIAZ"], channels=["Telegram"], quoted_text=V),
    _row("record_time", people=["DIAZ", "ORLOV"], channels=["Telegram"], quoted_text=V,
         window=_MAR20),
    _row("weekday_date", people=["DIAZ", "ORLOV"], channels=["Telegram"], quoted_text=V,
         window=_MAR22),
]  # fmt: skip
WEEKDAY_ROW = {
    "TEXT_WRONG_WEEKDAY_BESIDE_A_WEEKDAY_ROW": (
        f'On March 20, 2026, a Thursday, DIAZ wrote to ORLOV on Telegram "{V}", for Sunday, '
        "March 22, 2026.",
        False,
    ),
    "TEXT_WEEKDAY_ROW_CONTROL": (
        f'On March 20, 2026, DIAZ wrote to ORLOV on Telegram "{V}", for Sunday, March 22, 2026.',
        True,
    ),
}
HELD_CALLS = {
    "WEEKDAY_WRONG": f"ORLOV and DIAZ spoke by phone {_AT}, a Friday.",
    "WEEKDAY_NIGHT": f"ORLOV and DIAZ spoke by phone on a Sunday night, {_AT}.",
    # the right weekday, but no row reads it
    "WEEKDAY_AFTER": f"ORLOV and DIAZ spoke by phone {_AT}, a Monday.",
    "MESSAGING_APP": f"ORLOV and DIAZ had a messaging app call {_AT}.",
    "APP_CALL": f"ORLOV and DIAZ had an app call {_AT}.",
    # a lone zone word `written_zone` does not read, whatever follows it (overseer probe run 9)
    "LONE_LOCAL": f"ORLOV and DIAZ spoke by phone {_AT}, local time.",
    "LONE_PT": f"ORLOV and DIAZ spoke by phone {_AT}, pt.",
}
HELD_TEXTS = {
    "TEXT_WEEKDAY_WRONG": f'On March 7, 2026, a Friday, ORLOV texted DIAZ "{Q}".',
}
# A zone's name after the date is read as "(UTC)" is, with or without a comma or "in", and the
# phone keeps another clock: no row tests the claim, never one in the phone's own zone.
ANOTHER_ZONE = {
    "CALL_PACIFIC": f"ORLOV and DIAZ spoke by phone {_AT} Pacific time.",
    "CALL_PACIFIC_COMMA": f"ORLOV and DIAZ spoke by phone {_AT}, Pacific time.",
    "CALL_IN_PACIFIC": f"ORLOV and DIAZ spoke by phone {_AT}, in Pacific time.",
    # a region's word alone is a zone there too (find I4 of 2026-12-30): not tested, no longer
    # tested in the phone's zone with the word held as unread
    "LONE_PACIFIC": f"ORLOV and DIAZ spoke by phone {_AT}, Pacific.",
    "LONE_PACIFIC_ZONE": f"ORLOV and DIAZ spoke by phone {_AT} in the Pacific zone.",
    "LONE_MOUNTAIN": f"ORLOV and DIAZ spoke by phone {_AT} Mountain.",
    "LONE_CENTRAL": f"ORLOV and DIAZ spoke by phone {_AT}, Central.",
    "TEXT_PACIFIC": f'On March 7, 2026 Pacific time, ORLOV texted DIAZ "{Q}".',
    "TEXT_PACIFIC_COMMA": f'On March 7, 2026, Pacific time, ORLOV texted DIAZ "{Q}".',
}
KEPT = {
    # "(UTC)" right after the date is read: the range is in UTC, and Call Log!8 is there
    "ZONE_READ": (f"ORLOV and DIAZ spoke by phone {_AT} (UTC).", BOTH),
    "ZONE_SAME": (f"ORLOV and DIAZ spoke by phone {_AT} Eastern time.", BOTH),
    "PLAIN_CALL": (f"ORLOV and DIAZ spoke by phone {_AT}.", BOTH),
    # a lone region word naming the zone the window was read in (Eastern, as a13 D122 writes
    # "8:41 a.m. Eastern") says nothing the rows do not read
    "LONE_SAME_ZONE": (f"ORLOV and DIAZ spoke by phone {_AT}, Eastern.", BOTH),
    "TEXT_PLAIN": (f'On March 7, 2026, ORLOV texted DIAZ "{Q}".', TEXTED),
    # a weekday right before its date is checked against it (`weekday_mismatch`)
    "TEXT_WEEKDAY_BEFORE_DATE": (f'On Saturday, March 7, 2026, ORLOV texted DIAZ "{Q}".', TEXTED),
}

# Claude duet on 1af1b61: a weekday several spaces or a line break before its date (March 9,
# 2026 is a Monday), and a zone after the date that the window's words, stopping before the
# year, do not read. Each row is the call row on DIAZ's 23:39 EDT call.
_SPREAD = {**BOTH[0]["window"], "as_written": "March 9, 2026 at about 11:40 p.m."}
_NO_YEAR = {**BOTH[0]["window"], "as_written": "at about 11:40 p.m. on March 9"}
UNREAD_GAPS = {
    "WEEKDAY_LINE_BREAK": (
        "ORLOV and DIAZ spoke by phone on Wednesday,\r\n March 9, 2026 at about 11:40 p.m.",
        [{**BOTH[0], "window": _SPREAD}],
    ),
    "WEEKDAY_SPACES": (
        "ORLOV and DIAZ spoke by phone on Wednesday,    March 9, 2026 at about 11:40 p.m.",
        [{**BOTH[0], "window": _SPREAD}],
    ),
    "WEEKDAY_SPACES_NO_COMMA": (
        "ORLOV and DIAZ spoke by phone on Wednesday     March 9, 2026 at about 11:40 p.m.",
        [{**BOTH[0], "window": _SPREAD}],
    ),
    "ZONE_AFTER_A_WINDOW_WITHOUT_ITS_YEAR": (
        f"ORLOV and DIAZ spoke by phone {_AT} (UTC).",
        [{**BOTH[0], "window": _NO_YEAR}],
    ),
}
# Claude duet on 2e4dc27: `weekday_mismatch` judges a date with no year only when one year is
# stated, and the paragraph may name two, so a weekday beside a date with no year is no row's
# (March 9, 2026 is a Monday)
_WD_NO_YEAR = {**BOTH[0]["window"], "as_written": "on Wednesday, March 9 at about 11:40 p.m."}
_WD_YEAR = {**BOTH[0]["window"], "as_written": "on Monday, March 9, 2026 at about 11:40 p.m."}
# Claude duet on 5557d06: a weekday followed by "records show" and then the date, which the
# filler's own reading blanks, was let go though the time check never compares it
_MAR9 = {**BOTH[0]["window"], "as_written": "March 9, 2026 at about 11:40 p.m."}
_MAR7 = {**_DAY, "as_written": "March 7, 2026"}
TEXTED_MAR7 = [
    _row("sender", people=["ORLOV"], channels=["SMS"], quoted_text=Q),
    _row("record_time", people=["ORLOV", "DIAZ"], channels=["SMS"], quoted_text=Q, window=_MAR7),
]
BLANKED_WORDS = {
    "CALL_RECORDS_SHOW": (
        "ORLOV and DIAZ spoke by phone on Wednesday, records show March 9, 2026 at about"
        " 11:40 p.m.",
        [{**BOTH[0], "window": _MAR9}],
        False,
    ),
    "CALL_RECORDS_SHOW_CONTROL": (
        "ORLOV and DIAZ spoke by phone on Monday, March 9, 2026 at about 11:40 p.m.",
        [{**BOTH[0], "window": _MAR9}],
        True,
    ),
    "CALL_NBSP_WRONG": (
        "ORLOV and DIAZ spoke by phone on Wednesday,\u00a0\u00a0March 9, 2026 at about 11:40 p.m.",
        [{**BOTH[0], "window": _MAR9}],
        False,
    ),
    "CALL_NBSP_CONTROL": (
        "ORLOV and DIAZ spoke by phone on Monday,\u00a0\u00a0March 9, 2026 at about 11:40 p.m.",
        [{**BOTH[0], "window": _MAR9}],
        True,
    ),
    "TEXT_RECORDS_SHOW": (
        f'On Friday, records show March 7, 2026, ORLOV texted DIAZ "{Q}".',
        TEXTED_MAR7,
        False,
    ),
    "TEXT_PHONE_SHOWED": (
        f'On Friday, phone showed March 7, 2026, ORLOV texted DIAZ "{Q}".',
        TEXTED_MAR7,
        False,
    ),
    "TEXT_RECORDS_SHOW_CONTROL": (
        f'On Saturday, March 7, 2026, ORLOV texted DIAZ "{Q}".',
        TEXTED_MAR7,
        True,
    ),
}
YEARLESS = {
    "WEEKDAY_BESIDE_A_DATE_WITH_NO_YEAR": (
        "ORLOV and DIAZ spoke by phone on Wednesday, March 9 at about 11:40 p.m.",
        [{**BOTH[0], "window": _WD_NO_YEAR}],
        False,
    ),
    "WEEKDAY_BESIDE_A_DATE_WITH_ITS_YEAR": (
        "ORLOV and DIAZ spoke by phone on Monday, March 9, 2026 at about 11:40 p.m.",
        [{**BOTH[0], "window": _WD_YEAR}],
        True,
    ),
}


@pytest.fixture(scope="module")
def case03(tmp_path_factory):
    out = tmp_path_factory.mktemp("case03")
    gold = {
        json.loads(line)["claim_id"]: json.loads(line)
        for line in (ROOT / "eval/gold/case03/gold.jsonl").read_text("utf-8").splitlines()
    }
    texts = {
        **HELD_CALLS,
        **HELD_TEXTS,
        **ANOTHER_ZONE,
        **{k: v for k, (v, _) in KEPT.items()},
        **{k: v for k, (v, _) in WEEKDAY_ROW.items()},
        **{k: v for k, (v, _) in UNREAD_GAPS.items()},
        **{k: v for k, (v, _, _) in YEARLESS.items()},
        **{k: v for k, (v, _, _) in BLANKED_WORDS.items()},
    }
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
@pytest.mark.usefixtures("any_date_or_length")
def test_a_weekday_zone_or_app_word_no_row_reads_keeps_the_event(case03, claim_id):
    answer = TEXTED if claim_id in HELD_TEXTS else BOTH
    made, _, decision = _audit(case03, claim_id, answer)
    assert [a for a in made if a.template_id == "event" and a.is_core], [a.text for a in made]
    assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize("claim_id", sorted(ANOTHER_ZONE))
def test_a_date_in_another_zone_is_never_read_in_the_phones(case03, claim_id):
    answer = TEXTED if claim_id.startswith("TEXT") else BOTH
    made, _, decision = _audit(case03, claim_id, answer)
    assert not [a for a in made if a.params.window is not None], [a.text for a in made]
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
    assert _weekday_zone_app_words(bare, eastern) == []
    assert _weekday_zone_app_words(bare, {"tz:America/Chicago"}) == ["eastern"]
    assert _weekday_zone_app_words(bare, eastern | {"tz:America/Chicago"}) == ["eastern"]
    assert _weekday_zone_app_words(bare, set()) == ["eastern"]
    # "standard", "daylight", "zone" and "local" name no one zone: always held
    local = "SUBJECT-1 wrote at 8:41 a.m. local"
    assert _weekday_zone_app_words(local, eastern) == ["local"]


@pytest.mark.usefixtures("any_date_or_length")
@pytest.mark.parametrize("claim_id", sorted(WEEKDAY_ROW))
def test_a_weekday_row_on_the_quote_never_frees_the_claims_own_weekday(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, VARICK)
    held = [a for a in made if a.template_id == "event" and a.is_core]
    if WEEKDAY_ROW[claim_id][1]:
        assert not held, [a.text for a in made]
        assert decision.verdict is Verdict.SUPPORTED
    else:
        assert held, [a.text for a in made]
        assert decision.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize("claim_id", sorted(UNREAD_GAPS))
def test_a_weekday_or_zone_the_window_does_not_read_never_passes(case03, claim_id):
    made, _, decision = _audit(case03, claim_id, UNREAD_GAPS[claim_id][1])
    assert decision.verdict is not Verdict.SUPPORTED, [a.text for a in made]


def test_a_weekday_any_white_space_before_its_date_is_checked():
    from core.audit.assumption_filler import weekday_mismatch

    for gap in (" ", "    ", "\r\n ", "\n\t"):
        assert weekday_mismatch(f"on Wednesday,{gap}March 9, 2026", set())
        assert not weekday_mismatch(f"on Monday,{gap}March 9, 2026", set())
    assert weekday_mismatch("on Wednesday     March 9, 2026", set())


@pytest.mark.parametrize("claim_id", sorted(YEARLESS))
def test_a_weekday_beside_a_date_with_no_year_is_held_when_the_paragraph_names_two_years(
    case03, claim_id
):
    # the paragraph names 2025 as well as 2026, so `weekday_mismatch` cannot judge "Wednesday,
    # March 9"; the weekday stays a word no row reads (Claude duet on 2e4dc27)
    (pid,) = case03.execute("SELECT paragraph_id FROM claims WHERE id = ?", (claim_id,)).fetchone()
    (before,) = case03.execute("SELECT text FROM govdoc_paragraphs WHERE id = ?", (pid,)).fetchone()
    case03.execute(
        "UPDATE govdoc_paragraphs SET text = ? WHERE id = ?",
        ("Between December 2025 and March 2026, ORLOV and DIAZ spoke often. " + before, pid),
    )
    try:
        text, answer, passes = YEARLESS[claim_id]
        made, _, decision = _audit(case03, claim_id, answer)
    finally:
        case03.execute("UPDATE govdoc_paragraphs SET text = ? WHERE id = ?", (before, pid))
    if passes:
        assert not [a for a in made if a.template_id == "event"], [a.text for a in made]
        assert decision.verdict is Verdict.SUPPORTED
    else:
        # nor does code pick a year for "March 9": nothing is tested (duet on #413's e3f66bd1)
        assert not made, [a.text for a in made]
        assert decision.verdict is Verdict.UNPROVEN


def _unread(conn, text: str) -> list[str]:
    """The claim's unread words beside a call row, as the filler reads them."""
    from core.audit.assumption_filler import LocalAssumptionFiller
    from tests.fake_model import FakeModel

    filler = LocalAssumptionFiller(FakeModel("{}"), conn, template=DRAFT)
    return filler.unread_words(text, (), {"call"})


def _held(conn, text: str, wd: str) -> bool:
    """Whether a word no check reads holds the weekday, alone or run into the next word."""
    return any(wd.casefold() in w for w in _unread(conn, text))


def test_a_weekday_is_read_only_beside_a_date_with_its_own_year(case03):
    from core.audit.assumption_filler import weekday_mismatch

    text = "ORLOV and DIAZ spoke by phone on Wednesday, March 9 at about 11:40 p.m."
    assert not weekday_mismatch(text, {2025, 2026})  # two years: not judged there
    assert "wednesday" in _unread(case03, text)
    dated = "ORLOV and DIAZ spoke by phone on Monday, March 9, 2026 at about 11:40 p.m."
    assert "monday" not in _unread(case03, dated)


# The invariant behind every weekday let go (validation overseer, Claude duet on 2e4dc27 and
# 5557d06, Arsh's whole-class rewrite on #332): a weekday the filler lets go is one the time
# check really judged on the claim as written, whatever years the paragraph states. Each is
# read through `unread_words` on the claim itself, and `weekday_mismatch` on the same claim as
# `check_window` reads it.
_WEEKDAY_FORMS = [
    "on {wd}, March 9 at about 11:40 p.m.",
    "on {wd}, March 9, 2026 at about 11:40 p.m.",
    "on {wd}, 3/9/26 at about 11:40 p.m.",
    "on {wd}, 3/9/2026 at about 11:40 p.m.",
    "on {wd}, 9 March 2026 at about 11:40 p.m.",
    "on {wd}, March 9th, 2026 at about 11:40 p.m.",
    "on {wd}, Mar. 9, 2026 at about 11:40 p.m.",
    "on {wd} the 9th of March 2026 at about 11:40 p.m.",
    "on {wd}, March 9, '26 at about 11:40 p.m.",
    "on {wd}, 2026-03-09 at about 11:40 p.m.",
    "on {wd} night, March 9, 2026 at about 11:40 p.m.",
    "on {wd} (March 9, 2026) at about 11:40 p.m.",
    "on {wd} March 9 2026 at about 11:40 p.m.",
    "on {wd},\r\n March 9, 2026 at about 11:40 p.m.",
    "on {wd}, March 9, 2026, and again on March 12 at about 11:40 p.m.",
    "on {wd}, March 9, 2025 or 2026 at about 11:40 p.m.",
    "on {wd}, records show March 9, 2026 at about 11:40 p.m.",
    "on {wd}, phone showed March 9, 2026 at about 11:40 p.m.",
    "on {wd}, the records say, March 9, 2026 at about 11:40 p.m.",
]
_WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


@pytest.mark.parametrize("form", _WEEKDAY_FORMS)
@pytest.mark.parametrize("upper", [False, True])
def test_every_weekday_let_go_is_one_weekday_mismatch_judges(case03, form, upper):
    from core.audit.assumption_filler import _flat, _unquoted, weekday_mismatch

    def text(wd: str) -> str:
        line = "ORLOV and DIAZ spoke by phone " + form.format(wd=wd)
        return line.upper() if upper else line

    let_go = [wd for wd in _WEEKDAY_NAMES if not _held(case03, text(wd), wd)]
    if not let_go:
        return  # held whatever the weekday: no check reads it
    for years in (set(), {2026}, {2025, 2026}):
        # judged, not skipped: one weekday is the date's, and the six others are mismatches
        wrong = [wd for wd in _WEEKDAY_NAMES if weekday_mismatch(_unquoted(_flat(text(wd))), years)]
        assert len(wrong) == 6, (form, years, let_go, wrong)


# Built from parts, so a new form is held by default: a weekday, a separator of 0 to 3
# characters of each kind, and the date with or without its year. Only the right weekday,
# right before a date with its own year, is ever let go.
_SEP_PARTS = [" ", "\t", "\n", "\r\n", "\u00a0", ","]
_SEPS = sorted(
    {""}
    | set(_SEP_PARTS)
    | {a + b for a in _SEP_PARTS for b in _SEP_PARTS}
    | {a + b + c for a in (",", " ") for b in _SEP_PARTS for c in (" ", "\u00a0", "\t")}
    | {", records show ", ", phone showed ", " - ", " the ", ", on "}
)


@pytest.mark.parametrize("year", [", 2026", ""])
@pytest.mark.parametrize("wd", ["Monday", "Wednesday"])
def test_a_weekday_built_from_parts_is_let_go_only_where_judged_right(case03, wd, year):
    from core.audit.assumption_filler import _flat, _unquoted, weekday_mismatch

    for sep in _SEPS:
        text = f"ORLOV and DIAZ spoke by phone on {wd}{sep}March 9{year} at about 11:40 p.m."
        if _held(case03, text, wd):
            continue
        # let go: the claim as `check_window` reads it holds this weekday right before its
        # date, with its own year, and it is the date's weekday
        assert year and wd == "Monday", repr(text)
        assert not weekday_mismatch(_unquoted(_flat(text)), set()), repr(text)
        assert weekday_mismatch(_unquoted(_flat(text.replace("Monday", "Friday"))), set())


@pytest.mark.parametrize("claim_id", sorted(BLANKED_WORDS))
@pytest.mark.usefixtures("any_date_or_length")
def test_a_weekday_the_time_check_never_compares_keeps_the_event(case03, claim_id):
    # a weekday is let go only where `weekday_mismatch`, on the claim as written, compared it
    # with its date (Claude duet on 5557d06, Arsh's whole-class rewrite on #332)
    _, answer, passes = BLANKED_WORDS[claim_id]
    made, _, decision = _audit(case03, claim_id, answer)
    held = [a for a in made if a.template_id == "event" and a.is_core]
    if passes:
        assert not held, [a.text for a in made]
        assert decision.verdict is Verdict.SUPPORTED
    else:
        # held: the weekday stays an unread word (core event), or the time check refuses the
        # window outright for a weekday it judged wrong
        assert decision.verdict is Verdict.UNPROVEN, [a.text for a in made]
        if "RECORDS" in claim_id or "SHOWED" in claim_id:
            assert held, [a.text for a in made]

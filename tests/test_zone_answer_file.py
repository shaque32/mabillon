"""An answer to the phone-zone question stands only for the file it was given for (zone hold
1.0.1; Grok's post-merge check of #403). Device ids come from file names, so a file removed
before the first audit and another added under its name gives a different phone the same id:
it is asked again. The same file added again keeps its answer, since its bytes are the same.
Synthetic case01 and case03 phones only (both files state America/New_York); no model."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core import zones
from core.audit import zone_hold
from core.casework import cases, remove
from core.db import connect
from core.report.html import zone_answers
from core.review import actions, audit_log, device_names
from core.review.status import claim_state
from eval import run_pipeline
from tests.test_encryption import _import
from tests.test_zone_hold import (
    MINUTE,
    PHONES,
    Fake,
    _asm,
    _audit,
    _flips,
    _held,
    _verdict,
    _waits,
)
from ui.zone_question import unanswered


def zone_question_pending(conn) -> bool:  # noqa: ANN001
    """A phone the Case page and Set up still ask the question of."""
    return bool(unanswered(conn))


EXPERT = "expert:Test Expert"
NY = "America/New_York"
LATER = datetime(2026, 11, 6, 12, 5, tzinfo=UTC)


@pytest.fixture(scope="module")
def phones(tmp_path_factory) -> dict[str, Path]:
    """case01's two phones, and case03's first phone under the name of case01's first."""
    out: dict[str, Path] = {}
    for case in ("case01", "case03"):
        meta = run_pipeline.ensure_reports(case)
        for s in meta["sources"]:
            out[f"{case}/{s['source_id']}"] = run_pipeline.synthetic_dir(case) / s["file"]
    other = tmp_path_factory.mktemp("other") / out["case01/item1"].name
    shutil.copyfile(out["case03/item1"], other)
    out["other"] = other
    return out


def _case(tmp_path: Path, phones: dict[str, Path], *files: str) -> cases.Case:
    case = cases.create_case(tmp_path / "cases", "Synthetic zone answers", EXPERT)
    for f in files:
        _import(case, phones[f], "report")
    return case


def _remove(case: cases.Case, source_id: str) -> None:
    conn = connect(case.db)
    try:
        remove.remove_file(case, conn, source_id, EXPERT, "Wrong file.", clock=lambda: LATER)
    finally:
        conn.close()


def _answer(case: cases.Case, device_id: str, answer: str = zone_hold.KEPT) -> None:
    conn = connect(case.db)
    try:
        actions.answer_zone_question(conn, device_id, answer, EXPERT)
    finally:
        conn.close()


def _copies(db: Path) -> tuple[set[str], set[str]]:
    """The phones with an answer as the citation tracer and the independent reference read
    them: neither imports the product's rule."""
    from eval import zone_hold_signed
    from eval.fidelity.case_facts import Facts
    from eval.fidelity.case_words import CaseWords
    from eval.fidelity.phone_zones import PhoneZones

    facts = Facts(db, {"item1": NY})
    traced = set(PhoneZones(facts, CaseWords(facts.db)).now)
    conn = connect(db)
    try:
        return traced, zone_hold_signed.read_case(conn).kept
    finally:
        conn.close()


def _items(conn, device_id: str) -> list[str]:  # noqa: ANN001
    """The report's Limitations items that list an answer for this phone."""
    return [i for i in zone_answers(conn, {}) if f"({device_id})" in i and "answered on" in i]


def test_a_phone_from_another_file_under_the_same_name_is_asked_again(tmp_path, phones):
    case = _case(tmp_path, phones, "case01/item1")
    _answer(case, "dev:item1")
    _remove(case, "item1")
    _import(case, phones["other"], "report")
    conn = connect(case.db)
    try:
        label = conn.execute("SELECT label FROM devices WHERE id = 'dev:item1'").fetchone()[0]
        assert "14 Pro" in label  # case03's phone, with case01's phone's id and zone
        assert zone_hold.ZoneHold.build(conn).stated == {"dev:item1": NY}
        assert zone_hold.answers(conn) == {}
        hold = zone_hold.ZoneHold.build(conn)
        assert hold.kept == set()
        assert _held(hold.check(Fake(_flips), _asm(MINUTE), conn))
        assert zone_question_pending(conn)  # the Case page and Set up ask it again
        assert _items(conn, "dev:item1") == []  # Limitations list no answer for it
    finally:
        conn.close()
    assert _copies(case.db) == (set(), set())


def test_the_same_file_added_again_keeps_its_answer(tmp_path, phones):
    case = _case(tmp_path, phones, "case01/item1")
    _answer(case, "dev:item1")
    _remove(case, "item1")
    _import(case, phones["case01/item1"], "report")
    conn = connect(case.db)
    try:
        assert set(zone_hold.answers(conn)) == {"dev:item1"}
        assert zone_hold.ZoneHold.build(conn).kept == {"dev:item1"}
        assert not zone_question_pending(conn)
        assert len(_items(conn, "dev:item1")) == 1
    finally:
        conn.close()
    assert _copies(case.db) == ({"dev:item1"}, {"dev:item1"})


def test_replacing_one_phone_leaves_the_other_phones_answer(tmp_path, phones):
    case = _case(tmp_path, phones, "case01/item1", "case01/item2")
    _answer(case, "dev:item1")
    _answer(case, "dev:item2", zone_hold.UNKNOWN)
    _remove(case, "item1")
    _import(case, phones["other"], "report")
    conn = connect(case.db)
    try:
        got = zone_hold.answers(conn)
        assert set(got) == {"dev:item2"} and got["dev:item2"].answer == zone_hold.UNKNOWN
        hold = zone_hold.ZoneHold.build(conn)
        assert hold.kept == set()
        assert hold.phones(_asm(MINUTE)) == ["dev:item1", "dev:item2"]
        assert _items(conn, "dev:item1") == [] and len(_items(conn, "dev:item2")) == 1
    finally:
        conn.close()


def test_an_answer_that_names_no_file_stands_only_if_given_after_its_file_came_in(tmp_path, phones):
    """An answer stored before 1.0.1 has no file hash. Given after the phone's file was imported,
    it was given for that file (another comes in only after the old one is removed), so an audit
    that used it is still reported with it; given before, it counts as not given."""
    case = _case(tmp_path, phones, "case01/item1")
    conn = connect(case.db)
    try:
        imported = datetime.fromisoformat(
            conn.execute("SELECT imported_at_utc FROM sources WHERE id = 'item1'").fetchone()[0]
        )
        sha = zone_hold.file_of(conn, "dev:item1")
        assert sha == conn.execute("SELECT sha256 FROM sources WHERE id = 'item1'").fetchone()[0]

        def old_answer(at: datetime) -> None:
            with conn:
                audit_log.append(
                    conn,
                    at,
                    EXPERT,
                    zone_hold.ANSWER_ACTION,
                    {"device_id": "dev:item1", "label": "x", "zone": NY,
                     "answer": zone_hold.KEPT},
                )  # fmt: skip

        old_answer(imported - timedelta(minutes=1))  # before the file came in
        assert zone_hold.answers(conn) == {}
        assert zone_question_pending(conn)
        assert _copies(case.db) == (set(), set())
        old_answer(imported + timedelta(minutes=1))
        assert set(zone_hold.answers(conn)) == {"dev:item1"}
        assert _copies(case.db) == ({"dev:item1"}, {"dev:item1"})
        actions.answer_zone_question(conn, "dev:item1", zone_hold.OTHER, EXPERT)
        entry = conn.execute(
            "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq DESC LIMIT 1",
            (zone_hold.ANSWER_ACTION,),
        ).fetchone()[0]
        assert json.loads(entry)[zone_hold.FILE_KEY] == sha
        assert zone_hold.answers(conn)["dev:item1"].answer == zone_hold.OTHER
    finally:
        conn.close()


def test_after_the_audit_an_answer_for_another_file_is_not_used(tmp_path):
    """case01 built by the eval, both phones answered "kept", then item1's file is another file:
    the audit holds C10 on dev:item1 and Limitations ask about it, not list the old answer."""
    conn = run_pipeline.build_case("case01", tmp_path / "case01.db")
    try:
        for did in PHONES:
            actions.answer_zone_question(conn, did, zone_hold.KEPT, EXPERT)
        _audit(conn)
        assert not _waits(conn, "C10")
        decided = _verdict(conn, "C10")
        with conn:  # stands in for item1 removed and another file added under its name
            conn.execute("UPDATE sources SET sha256 = ? WHERE id = 'item1'", ("0" * 64,))
        assert set(zone_hold.answers(conn)) == {"dev:item2"}
        _audit(conn)
        assert _waits(conn, "C10") and _verdict(conn, "C10") is not decided
        st = claim_state(conn, "C10")
        assert st is not None
        items = zone_answers(conn, {}, [st])
        assert _items(conn, "dev:item1") == []
        assert any("(dev:item1)" in i and "is not answered" in i for i in items), items
    finally:
        conn.close()


# ---------------------------------------------------------------- the zone given, and the names


def test_a_zone_given_for_a_phone_goes_with_its_file(tmp_path, phones):
    """The same carry-over for the zone the examiner gave a phone whose file states none: removing
    the file clears it in the audit log first, so another phone added under its name is never read
    in it. The document's names for a phone already keep the file until they are cleared."""
    case = _case(tmp_path, phones, "case01/item1")
    conn = connect(case.db)
    with conn:  # stands in for a file that states no zone
        conn.execute("UPDATE devices SET timezone = NULL WHERE id = 'dev:item1'")
    actions.set_device_zone(conn, "dev:item1", "America/Chicago", EXPERT)
    actions.name_device(conn, "dev:item1", ["TARGET PHONE"], EXPERT)
    conn.close()
    with pytest.raises(actions.ReviewError, match="document names for its phone"):
        _remove(case, "item1")
    conn = connect(case.db)
    actions.name_device(conn, "dev:item1", [], EXPERT)
    conn.close()
    _remove(case, "item1")
    _import(case, phones["other"], "report")
    conn = connect(case.db)
    try:
        with conn:
            conn.execute("UPDATE devices SET timezone = NULL WHERE id = 'dev:item1'")
        assert zones.given_zones(conn) == {} and device_names.logged_names(conn) == {}
        assert zones.device_zones(conn).get("dev:item1") is None
        actions_logged = [
            (a, json.loads(p))
            for a, p in conn.execute("SELECT action, payload_json FROM audit_log ORDER BY seq")
        ]
        cleared = [i for i, (a, p) in enumerate(actions_logged) if a == zones.GIVEN_ACTION]
        removed = [i for i, (a, _) in enumerate(actions_logged) if a == remove.ACTION]
        assert actions_logged[cleared[-1]][1]["zone"] is None and cleared[-1] < removed[-1]
    finally:
        conn.close()


def test_a_zone_given_to_a_phone_whose_file_now_states_one_never_keeps_the_file(tmp_path, phones):
    """A zone the screen can't clear (the file states one) is cleared with the file too."""
    case = _case(tmp_path, phones, "case01/item1")
    conn = connect(case.db)
    with conn:
        conn.execute("UPDATE devices SET timezone = NULL WHERE id = 'dev:item1'")
    actions.set_device_zone(conn, "dev:item1", "America/Chicago", EXPERT)
    with conn:
        conn.execute("UPDATE devices SET timezone = ? WHERE id = 'dev:item1'", (NY,))
    with pytest.raises(actions.ReviewError, match="records this phone"):
        actions.set_device_zone(conn, "dev:item1", "", EXPERT)
    conn.close()
    _remove(case, "item1")
    conn = connect(case.db)
    try:
        assert zones._newest_given(conn) == {}
    finally:
        conn.close()


def test_a_removal_that_fails_keeps_the_zone_given_for_its_phone(tmp_path, phones, monkeypatch):
    """The zone is cleared in the same write as the file's rows: both or neither."""
    case = _case(tmp_path, phones, "case01/item1")
    conn = connect(case.db)
    with conn:
        conn.execute("UPDATE devices SET timezone = NULL WHERE id = 'dev:item1'")
    actions.set_device_zone(conn, "dev:item1", "America/Chicago", EXPERT)
    conn.close()

    def broken(conn, source_id):  # noqa: ANN001, ANN202
        raise RuntimeError("stopped halfway")

    monkeypatch.setattr(remove, "delete_rows", broken)
    with pytest.raises(RuntimeError, match="stopped halfway"):
        _remove(case, "item1")
    conn = connect(case.db)
    try:
        assert zones.given_zones(conn)["dev:item1"][0] == "America/Chicago"
        assert conn.execute("SELECT 1 FROM sources WHERE id = 'item1'").fetchone()
    finally:
        conn.close()


@pytest.mark.parametrize("added_again", [False, True])
def test_a_second_removal_of_a_file_already_removed_is_refused(tmp_path, phones, added_again):
    """Two removals of one file (two tabs): the second finds it gone under its write lock, also
    when the first tab added the same file again meanwhile (a new import of the same bytes)."""
    case = _case(tmp_path, phones, "case01/item1")
    conn = connect(case.db)
    real = remove._blockers

    def first_removes_it(c, source_id):  # noqa: ANN001, ANN202 - the other tab wins meanwhile
        remove._blockers = real
        _remove(case, "item1")
        if added_again:
            _import(case, phones["case01/item1"], "report")
        return real(c, source_id)

    remove._blockers = first_removes_it
    try:
        with pytest.raises(actions.ReviewError, match="already removed"):
            remove.remove_file(case, conn, "item1", EXPERT, "Wrong file.", clock=lambda: LATER)
    finally:
        remove._blockers = real
        conn.close()
    conn = connect(case.db)
    try:
        logged = conn.execute(
            "SELECT count(*) FROM audit_log WHERE action = ?", (remove.ACTION,)
        ).fetchone()[0]
        assert logged == 1
        assert bool(conn.execute("SELECT 1 FROM sources WHERE id = 'item1'").fetchone()) is (
            added_again
        )
    finally:
        conn.close()


def test_an_answer_or_a_zone_for_a_file_no_longer_in_the_case_is_refused(tmp_path, phones):
    """Grok on #405: a page shown before the phone's file was replaced sends the old file's
    SHA-256; the answer and the given zone are refused, and nothing is logged."""
    case = _case(tmp_path, phones, "case01/item1")
    conn = connect(case.db)
    old = zone_hold.file_of(conn, "dev:item1")
    conn.close()
    _remove(case, "item1")
    _import(case, phones["other"], "report")
    conn = connect(case.db)
    try:
        logged = conn.execute("SELECT count(*) FROM audit_log").fetchone()[0]
        with pytest.raises(actions.ReviewError, match="replaced since the page was shown"):
            actions.answer_zone_question(conn, "dev:item1", zone_hold.KEPT, EXPERT, shown_file=old)
        with conn:
            conn.execute("UPDATE devices SET timezone = NULL WHERE id = 'dev:item1'")
        with pytest.raises(actions.ReviewError, match="replaced since the page was shown"):
            actions.set_device_zone(conn, "dev:item1", "America/Chicago", EXPERT, shown_file=old)
        assert conn.execute("SELECT count(*) FROM audit_log").fetchone()[0] == logged
        now = zone_hold.file_of(conn, "dev:item1")
        actions.set_device_zone(conn, "dev:item1", "America/Chicago", EXPERT, shown_file=now)
        assert zones.given_zones(conn)["dev:item1"][0] == "America/Chicago"
    finally:
        conn.close()


def test_an_answer_naming_an_empty_file_counts_as_not_given(tmp_path, phones):
    """An empty `source_sha256` names no file: not read as an answer from before the key, in the
    product, the tracer or the reference."""
    case = _case(tmp_path, phones, "case01/item1")
    conn = connect(case.db)
    try:
        with conn:
            audit_log.append(
                conn,
                datetime.now(UTC) + timedelta(minutes=1),
                EXPERT,
                zone_hold.ANSWER_ACTION,
                {"device_id": "dev:item1", "label": "x", "zone": NY, "answer": zone_hold.KEPT,
                 zone_hold.FILE_KEY: ""},
            )  # fmt: skip
        assert zone_hold.answers(conn) == {}
    finally:
        conn.close()
    assert _copies(case.db) == (set(), set())

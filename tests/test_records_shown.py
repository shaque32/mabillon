"""The records near an untested claim (core/report/records_shown.py): what the loose reader
reads, every word it did not use, which records come into view, and that nothing is stored.
Runs on the scripted demo (synthetic case01)."""

from __future__ import annotations

import contextlib
import html
import re
import sqlite3
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.bundle.export import export_bundle
from core.casework import cases
from core.contracts import Claim, ClaimStatus, ClaimType
from core.db import connect
from core.report import records_shown
from core.report.html import REPORT_VERSION
from core.timeline import stated
from eval import demo
from tests.test_read_more import HOST, PORT, app, get  # noqa: F401
from ui import pages
from ui.app import App, Request


@pytest.fixture(scope="module")
def conn(tmp_path_factory) -> sqlite3.Connection:
    root = tmp_path_factory.mktemp("near")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    return sqlite3.connect(f"file:{case.db}?mode=ro", uri=True)


@pytest.fixture(scope="module")
def finder(conn) -> records_shown.Finder:
    return records_shown.Finder(conn)


def _claim(conn: sqlite3.Connection, text: str) -> Claim:
    para = conn.execute("SELECT paragraph_id FROM claims LIMIT 1").fetchone()[0]
    return Claim(
        id="X1",
        paragraph_id=para,
        text=text,
        claim_type=ClaimType.COMMUNICATION,
        status=ClaimStatus.ACCEPTED,
    )


def _find(finder: records_shown.Finder, text: str) -> tuple[records_shown.Shown, dict]:
    shown = finder.find(_claim(finder.conn, text))
    return shown, {k: tuple(_said(t) for t in terms) for k, terms in shown.looked_for}


def _said(t: records_shown.Term) -> str:
    cited = " / ".join(t.cited)
    return f"{cited} ({t.own})" if cited and t.own else cited or t.own


def _why(shown: records_shown.Shown, record_id: str) -> dict[str, tuple[str, ...]]:
    why = shown.why[shown.record_ids.index(record_id)]
    terms = ("found", "not_with", "not_on", "not_under", "not_a", "not_held")
    return {k: tuple(_said(t) for t in getattr(why, k)) for k in terms}


def _bodies(conn: sqlite3.Connection, ids: tuple[str, ...]) -> list[str]:
    return [
        r[0]
        for i in ids
        for r in conn.execute("SELECT body FROM messages WHERE id = ?", (i,)).fetchall()
    ]


def _page(conn: sqlite3.Connection, text: str) -> str:
    out = pages._near_records(conn, SimpleNamespace(claim=_claim(conn, text)))
    return html.unescape(re.sub(r"<[^>]+>", " ", out))


def test_a_quoted_message_comes_into_view_with_what_was_looked_for(finder):
    shown, looked = _find(
        finder, 'On March 19, 2026, PETROV texted REYES: "dont text me about it".'
    )
    assert any("dont text me about it" in b for b in _bodies(finder.conn, shown.record_ids))
    assert looked["Party"] == ("PETROV", "REYES")
    assert looked["Time"] == ("March 19, 2026",)
    assert looked["Words"] == ("dont text me about it",)
    assert not shown.quotes_missed


def test_words_no_message_holds_are_said_to_be_missing_and_never_unsent(conn, finder):
    text = 'On March 19, 2026, PETROV texted REYES: "bring the red wagon to the lighthouse".'
    shown, _ = _find(finder, text)
    assert shown.quotes_missed == ("bring the red wagon to the lighthouse",)
    page = _page(conn, text)
    assert "not found word for word in the messages searched" in page
    assert "That does not mean they were never sent." in page


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("PETROV only once called REYES.", ["only once"]),
        ("PETROV never called REYES before March 5, 2026.", ["never"]),
        ("On March 9, 2026, Item 1 made three video calls to REYES.", ["three video"]),
        ("PETROV deleted two messages to REYES.", ["deleted two"]),
        ("PETROV would call REYES back later.", ["would call", "back later"]),
        ("PETROV and REYES had no contact of any kind in March 2026.", ["no contact of any kind"]),
        ("REYES's cousin called PETROV.", ["cousin"]),
        ("PETROV wrote to REYES an hour after March 5, 2026.", ["hour after March 5"]),
    ],
)
def test_every_limiting_word_it_does_not_use_is_named(finder, text, left):
    shown, _ = _find(finder, text)
    for words in left:
        assert any(words in run for run in shown.not_used), (words, shown.not_used)


@pytest.mark.parametrize(
    ("text", "time"),
    [
        (
            "On March 9, 2026, between approximately 7:06 and 7:57 p.m., PETROV called REYES.",
            ("March 9, 2026", "between approximately 7:06 and 7:57 p.m."),
        ),
        (
            "PETROV's first text to REYES on March 9, 2026 arrived at about 7:03 p.m.",
            ("March 9, 2026", "at about 7:03 p.m."),
        ),
        ("In February and March 2026, PETROV texted REYES.", ("February and March 2026",)),
        ("PETROV texted REYES in March 2026.", ("March 2026",)),
        ("PETROV texted REYES the day after March 9, 2026.", ("the day after March 9, 2026",)),
        ("PETROV texted REYES two days before March 9, 2026.", ("two days before March 9, 2026",)),
    ],
)
def test_times_are_read_whole(finder, text, time):
    shown, looked = _find(finder, text)
    assert looked["Time"] == time
    assert not any(re.search(r"\d", run) for run in shown.not_used)


def test_a_day_counted_from_another_day_is_that_day(finder):
    r = finder.read(_claim(finder.conn, "PETROV texted REYES the day after March 9, 2026."))
    ((start, end, _, _),) = r.spans
    assert (f"{start:%m-%d}", f"{end:%m-%d}") == ("03-10", "03-11")
    r = finder.read(_claim(finder.conn, "PETROV texted REYES two days before March 9, 2026."))
    assert f"{r.spans[0][0]:%m-%d}" == "03-07"


def test_the_first_time_of_a_range_takes_the_seconds_half_of_the_day():
    ((_, _, at, end, zone),) = stated.clock_times("between approximately 4:06 and 4:57 p.m. EDT")
    assert (at.hour, at.minute, end and end.hour, zone) == (16, 6, 16, "Etc/GMT+4")


def test_an_app_the_case_lacks_is_named_and_no_word_is_made_an_app(finder):
    _, looked = _find(finder, "PETROV and REYES talked on Zoom on March 9, 2026.")
    assert looked["App"] == ("Zoom (no message or call in this case is filed under this app)",)
    for text in ("The TARGET PHONE sent REYES a message.", "PETROV spoke by phone with REYES."):
        assert "App" not in _find(finder, text)[1]


def test_nobody_to_look_for_shows_no_record_and_says_why(conn, finder):
    text = "The affidavit relies on reports for two devices."
    shown, _ = _find(finder, text)
    assert not shown.record_ids and not shown.searched
    page = _page(conn, text)
    assert "could not pick out records for this claim, so none is shown" in page
    assert "says nothing about whether the claim is right" in page


def test_nothing_near_says_what_was_searched_and_never_that_it_did_not_happen(conn, finder):
    text = "PETROV called (303) 555-0199."
    shown, looked = _find(finder, text)
    assert not shown.record_ids
    assert looked["Party"][-1] == "(303) 555-0199 (tied to no account in this case)"
    page = _page(conn, text)
    assert "No record there fits enough of what this search looked for to be shown" in page
    assert "This does not mean it did not happen" in page
    assert "item1.xlsx" in page


def test_a_saved_name_shared_with_the_claims_person_is_pointed_out_and_never_joined(conn):
    # the finder on a copy where another number is saved under one of PETROV's names
    copy = sqlite3.connect(":memory:")
    conn.backup(copy)
    f = records_shown.Finder(copy)
    r = f.read(_claim(copy, "PETROV texted REYES."))
    written, forms, _ = r.people[0]
    other = next(
        i
        for i in map(f._item, range(len(f.rows.ids)))
        if i.kind == "message" and not f._others(r, i) and len(i.accounts) > 1
    )
    theirs = {a for _, ids, _ in r.parties for a in ids}
    account = next(a for a in sorted(other.accounts - theirs) if not f.data.accounts[a].is_owner)
    copy.execute("UPDATE accounts SET display_name = ? WHERE id = ?", (sorted(forms)[0], account))
    f = records_shown.Finder(copy)
    r = f.read(_claim(copy, "PETROV texted REYES."))
    assert account not in {a for _, ids, _ in r.parties for a in ids}
    ((who, name, _),) = {n for n in f._namesakes(r, [other]) if n[0] == written}
    assert (who, name) == (written, sorted(forms)[0])


# ---------------------------------------------------------------- which records, and why


def _whys(shown: records_shown.Shown) -> list[dict[str, tuple[str, ...]]]:
    return [_why(shown, i) for i in shown.record_ids]


def test_two_names_a_claim_tells_apart_are_two_parties(finder):
    text = '"Dan P" is 212-555-0111, whereas "Marcus R" is 212-555-0122, REYES\'s number.'
    _, looked = _find(finder, text)
    assert looked["Party"] == ("Dan P / 212-555-0111", "Marcus R / 212-555-0122 / REYES")
    # a confirmed link ties PETROV to that number, and still the claim's two parties stay two
    _, looked = _find(finder, "PETROV is not the person who used 212-555-0111.")
    assert looked["Party"] == ("PETROV", "212-555-0111")


def test_every_record_says_why_it_is_there_and_who_is_on_it(conn, finder):
    text = 'PETROV sent REYES a WhatsApp message on March 20, 2026: "dont text me about it".'
    shown, _ = _find(finder, text)
    assert len(shown.why) == len(shown.record_ids) > 0
    quoted = [w for w in _whys(shown) if "the quoted words" in w["found"]]
    # the words were sent the day before, by text: the record is shown, with both said beside it
    assert quoted and all(w["not_on"] == ("March 20, 2026",) for w in quoted)
    assert all(w["not_under"] == ("WhatsApp",) for w in quoted)
    page = re.sub(r"\s+", " ", _page(conn, text))
    assert "Found by:" in page and "Not on: March 20, 2026" in page
    assert re.search(r"With \+12125550122 \( ?Marc Garage", page)


def test_another_day_is_shown_only_when_the_stated_day_has_nothing_that_fits(finder):
    on, _ = _find(finder, "PETROV called REYES on March 9, 2026.")
    assert on.record_ids and not any(w["not_on"] for w in _whys(on))
    off, _ = _find(finder, "PETROV called REYES on March 14, 2026.")
    calls = [w for w in _whys(off) if "call" in w["found"]]
    assert calls and all(w["not_on"] == ("March 14, 2026",) for w in calls)
    far, _ = _find(finder, "PETROV called REYES on March 14, 2025.")
    assert not far.record_ids  # a year away is no help


def test_a_record_with_only_one_of_two_people_is_not_shown(finder):
    shown, _ = _find(finder, "PETROV texted REYES on March 21, 2026.")
    assert shown.record_ids and not any(w["not_with"] for w in _whys(shown))


def test_at_the_very_time_stated_someone_else_is_shown_and_named(finder):
    # PETROV called Ilya at that minute, not REYES
    shown, _ = _find(finder, "At 7:17 p.m. on March 8, 2026, PETROV called REYES.")
    why = _why(shown, "call:item1:Call Log!8")
    assert why["not_with"] == ("REYES",) and why["found"][-1] == "call"


def test_only_the_claims_app_unless_the_claim_says_only(finder):
    apps = {n: finder.protos[finder.rows.side[k]].app for k, n in enumerate(finder.rows.ids)}
    some, _ = _find(finder, "PETROV and REYES talked on Telegram in March 2026.")
    assert {apps[i] for i in some.record_ids} == {"Telegram"}
    only, _ = _find(finder, "PETROV and REYES communicated only through Telegram in March 2026.")
    assert {apps[i] for i in only.record_ids} > {"Telegram"}


def test_an_app_a_record_is_about_is_not_where_it_is(finder):
    _, looked = _find(finder, "PETROV was sent verification codes for Telegram and Signal.")
    assert "App" not in looked


@pytest.mark.parametrize(
    "text",
    [
        "PETROV called it off on March 9, 2026.",
        "On March 9, 2026, someone calling himself Dan wrote to REYES.",
        "PETROV bought a video card on March 9, 2026.",
        "The records document that PETROV knew REYES.",
        "PETROV found no option to place a call on March 9, 2026.",
        "PETROV said REYES should not call his number.",
    ],
)
def test_an_everyday_word_is_not_a_kind_of_record(finder, text):
    shown, looked = _find(finder, text)
    kinds = set(looked.get("Kind of record", ()))
    assert not kinds & {"call", "video", "file"}, kinds
    assert shown.not_used


def test_a_clock_time_the_record_is_not_near_is_never_what_found_it(finder):
    shown, _ = _find(finder, "PETROV called REYES at 9:00 a.m. on March 9, 2026.")
    said = "at 9:00 a.m. on March 9, 2026 (that day, at another time)"
    assert shown.record_ids and all(said in w["found"] for w in _whys(shown))
    assert [_said(t) for t in shown.unmet] == ["at 9:00 a.m. on March 9, 2026"]


def test_a_time_that_belongs_to_something_else_is_left_and_named(finder):
    text = "On March 9, 2026 PETROV told REYES to meet him that Thursday at 8 p.m."
    shown, looked = _find(finder, text)
    assert looked["Time"] == ("March 9, 2026",)
    assert any("8 p.m" in run for run in shown.not_used)


@pytest.mark.parametrize(
    "text",
    [
        "PETROV texted REYES about a 6:00 PM pickup.",
        "The meeting PETROV and REYES arranged was set for 6 p.m. on March 20, 2026.",
        "PETROV gave REYES a release date of June 15th.",
    ],
)
def test_when_something_was_to_happen_is_not_when_a_record_was_made(finder, text):
    shown, looked = _find(finder, text)
    assert "Time" not in looked
    assert any(re.search(r"6:00|6 p\.m|June", run) for run in shown.not_used), shown.not_used


def test_a_clock_time_with_no_am_or_pm_is_looked_for_in_both_halves(finder):
    for said in ("7:17", "7:17 in the evening"):
        shown, _ = _find(finder, f"On March 8, 2026, around {said}, PETROV called Ilya.")
        why = _why(shown, "call:item1:Call Log!8")
        assert not shown.unmet and any(said in t and "another" not in t for t in why["found"])
    shown, _ = _find(finder, "On March 8, 2026, around 7:17 in the morning, PETROV called Ilya.")
    assert any("7:17 in the morning" in _said(t) for t in shown.unmet)


def test_a_contact_says_whose_phone_it_is_on_and_that_its_app_was_not_checked(finder):
    text = 'In his WhatsApp contacts PETROV saved 212-555-0122 as "Marc Garage".'
    shown, _ = _find(finder, text)
    contacts = [w for w in _whys(shown) if "contact" in w["found"]]
    assert contacts
    for why in contacts:
        assert "PETROV (this phone's owner)" in why["found"]
        assert why["not_under"] == ("WhatsApp (a contact is shown whatever app it is from)",)


def test_contacts_alone_still_say_what_none_of_them_has(conn):
    copy = sqlite3.connect(":memory:")
    conn.backup(copy)
    for table in ("attachments", "message_recipients", "messages", "calls"):
        copy.execute(f"DELETE FROM {table}")
    text = "The phone's contacts list saves REYES with 212-555-0133 and shows a call."
    shown, _ = _find(records_shown.Finder(copy), text)
    assert shown.record_ids and all(i.startswith("contact:") for i in shown.record_ids)
    assert [_said(t) for t in shown.unmet] == ["REYES", "call"]
    page = re.sub(r"\s+", " ", _page(copy, text))
    assert "None of the records shown fits: REYES ; call. One that does may still be" in page


def test_a_day_with_no_year_says_which_year_was_searched(finder):
    claim = _claim(finder.conn, "PETROV called REYES on March 9.")
    shown = finder.find(claim.model_copy(update={"paragraph_id": "none"}))
    (time,) = dict(shown.looked_for)["Time"]
    assert (time.cited, time.own) == (("March 9",), "no year in the claim; looked in 2026")
    assert shown.record_ids


@pytest.mark.parametrize(
    "words",
    [
        "from Monday, March 9, 2026, through Wednesday, March 11, 2026",
        "between March 9, 2026, and March 11, 2026",
        "week of March 9, 2026",
        "9 Mar 2026",
    ],
)
def test_a_range_is_one_time_and_a_day_may_come_first(finder, words):
    _, looked = _find(finder, f"PETROV texted REYES {words}.")
    assert looked["Time"] == (words,)


def test_each_word_the_claim_uses_for_an_app_is_shown(finder):
    r = finder.read(_claim(finder.conn, "PETROV sent REYES text messages (SMS) by SMS/MMS."))
    r.apps = {"Native Messages": ["SMS", "MMS"]}
    assert [w for ws in r.apps.values() for w in ws] == ["SMS", "MMS"]


def test_a_name_two_numbers_share_is_said(conn):
    copy = sqlite3.connect(":memory:")
    conn.backup(copy)
    copy.execute("UPDATE contacts SET name = 'Ilya work' WHERE name = 'Jake gym'")
    text = 'On March 8, 2026 PETROV called "Ilya".'
    shown, _ = _find(records_shown.Finder(copy), text)
    ((name, held),) = shown.shared_names
    assert name == "Ilya" and {n for n, _ in held} == {"Ilya", "Ilya work"}
    assert "has a name that starts with Ilya" in re.sub(r"\s+", " ", _page(copy, text))


def test_one_call_stored_twice_is_pointed_out(own_case):
    _, c = own_case
    text = "PETROV called REYES on March 9, 2026."
    assert not records_shown.find(c, _claim(c, text)).doubles
    c.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id, to_account_id,"
        " direction, ts_utc, duration_s) SELECT 'call:twin', source_id, 'twin', device_id, app,"
        " from_account_id, to_account_id, direction, '2026-03-09T23:58:05Z', duration_s"
        " FROM calls WHERE id = 'call:item1:Call Log!9'"
    )
    ((a, b),) = records_shown.find(c, _claim(c, text)).doubles
    assert {a, b} == {"call:item1:Call Log!9", "call:twin"}
    assert "may be one call stored twice" in re.sub(r"\s+", " ", _page(c, text))


def test_only_the_claims_and_the_evidences_words_are_marked_as_quoted(conn):
    """fmt.q marks words as someone else's: none of Mabillon's own may stand inside it."""
    for text in (
        "PETROV called (303) 555-0199 on Zoom at 9:00 a.m. on March 9, 2026.",
        "PETROV called REYES at 9:00 a.m. on March 9, 2026.",
        'PETROV sent REYES a WhatsApp message on March 20, 2026: "dont text me about it".',
    ):
        raw = pages._near_records(conn, SimpleNamespace(claim=_claim(conn, text)))
        cited = [html.unescape(x) for x in re.findall(r"class=['\"]q['\"]>(.*?)</span>", raw)]
        assert cited
        for own in (
            "in this case",
            "another time",
            "phone's owner",
            "the quoted words",
            "filed under",
        ):
            assert not any(own in x for x in cited), (own, cited)
        assert not any(x in ("call", "message") for x in cited)


def test_at_most_five_records_in_time_order_and_the_same_each_time(finder):
    text = "PETROV texted REYES in March 2026."
    a, b = _find(finder, text)[0], _find(finder, text)[0]
    assert a == b and 0 < len(a.record_ids) <= records_shown.SHOWN
    when = dict(zip(finder.rows.ids, finder.rows.times, strict=True))
    times = [when[i] for i in a.record_ids if i in when]
    assert times == sorted(times)


def test_the_untested_claims_page_shows_records_and_stores_nothing(app):  # noqa: F811
    def stored() -> list[str]:  # opening any claim page adds a line to the case's activity log
        with sqlite3.connect(f"file:{app.case.db}?mode=ro", uri=True) as c:
            return [x for x in c.iterdump() if '"audit_log"' not in x]

    before = stored()
    page = get(app, "/claim", id="D03")
    assert "<h3>Records near this claim</h3>" in page
    near = page.split("<h3>Records near this claim</h3>", 1)[1].split("Not tested:", 1)[0]
    assert "They decide nothing by themselves" in near
    # the line below says no check ran; "no record was searched" would deny the search above it
    assert "so no check was run" in page and "no record was searched" not in page
    assert "+12125550122" in near  # the call the claim is about
    assert "Tier: observed." in near
    # it never says a record fits or fails the claim, and gives no count of either
    said = re.sub(r'<span class="q">.*?</span>', "", near)
    assert not re.search(r"\b(match|differ|support|contradict|confirm|agree)", said, re.IGNORECASE)
    assert stored() == before


def test_a_tested_claim_has_no_such_panel_and_the_report_does_not_change(app):  # noqa: F811
    assert "Records near this claim" not in get(app, "/claim", id="C01")
    assert "Records near this claim" not in get(app, "/report")
    assert REPORT_VERSION == "0.45.2"


# ---------------------------------------------------------------- rows kept between pages


@pytest.fixture
def own_case(tmp_path):
    """A demo case of the test's own, to change."""
    demo.reset(tmp_path)
    (case,) = cases.list_cases(demo.cases_dir(tmp_path))
    c = sqlite3.connect(case.db)
    yield case, c
    c.close()


CALL = "On March 14, 2026, at 10:05 p.m., PETROV called +1 (212) 555-0122."


def _add_call(c: sqlite3.Connection, rid: str, when: str) -> None:
    c.execute(
        "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
        " to_account_id, direction, ts_utc) SELECT ?, source_id, ?, device_id, app,"
        " from_account_id, to_account_id, direction, ? FROM calls ORDER BY id LIMIT 1",
        (rid, rid, when),
    )
    c.commit()


def test_kept_rows_are_read_once_and_again_after_any_change(own_case):
    _, c = own_case
    kept = records_shown.Kept()
    first = kept.rows(c)
    assert kept.rows(c) is first  # nothing changed: not read again

    changes = (
        lambda: _add_call(c, "call:new", "2026-03-15T02:05:00Z"),
        lambda: c.execute("DELETE FROM calls WHERE id = 'call:new'"),
        lambda: c.execute("UPDATE sources SET sha256 = 'ff' WHERE rowid = 1"),
        lambda: c.execute("UPDATE sources SET imported_at_utc = '2026-12-24T00:00:00Z'"),
    )
    for change in changes:
        before = kept.rows(c)
        change()
        assert kept.rows(c) is not before


def test_only_importing_or_removing_a_file_writes_the_tables_kept_in_memory():
    """What Kept rests on (_stamp): any other code that changed a message or a call would leave
    an old panel on the screen."""
    write = re.compile(
        r"(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)"
        r"\s+[\"'`\[]?(?:(messages|calls|threads|message_recipients|attachments)\b|(\{))",
        re.IGNORECASE,
    )
    root = Path(records_shown.__file__).parents[2]
    named, any_table = set(), set()
    for d in ("core", "ui", "cli"):
        for f in (root / d).rglob("*.py"):
            for m in write.finditer(f.read_text(encoding="utf-8")):
                (named if m.group(1) else any_table).add(f.relative_to(root).as_posix())
    allowed = {"core/casework/remove.py"}
    assert {f for f in named if not f.startswith("core/ingest/")} <= allowed
    assert "core/ingest/ufdr.py" in named  # the search finds what it looks for
    # a table named by a variable: a bundle's export and check, each into a database of its own
    assert {f for f in any_table if not f.startswith("core/ingest/")} <= {
        *allowed,
        "core/bundle/export.py",
        "core/bundle/verify.py",
    }


def test_a_panel_from_kept_rows_is_never_older_than_the_case(own_case):
    """Whatever changes, the panel with kept rows is the panel read afresh."""
    _, c = own_case
    kept = records_shown.Kept()

    def panel() -> records_shown.Shown | None:
        shown = records_shown.find(c, _claim(c, CALL), kept)
        assert shown == records_shown.find(c, _claim(c, CALL))
        return shown

    before = panel()
    _add_call(c, "call:new", "2026-03-15T02:05:00Z")  # as an added file would
    added = panel()  # PETROV's call at the minute stated, though not with that number
    assert "call:new" in added.record_ids and "call:new" not in before.record_ids

    # names, links, owners and zones are never kept
    c.execute("UPDATE devices SET timezone = 'Asia/Tokyo'")
    assert panel() != added
    c.execute("UPDATE stipulations SET status = 'proposed', decided_by = NULL")
    unowned = panel()
    c.execute("DELETE FROM identity_links")
    c.execute("UPDATE persons SET name = 'IVANOV'")
    assert panel() != unowned


def test_closing_or_locking_a_case_drops_its_rows(own_case, tmp_path):
    case, _ = own_case
    a = App(home=case.db.parent.parent, port=PORT, model_check=None)
    a.open_case(case)
    get(a, "/claim", id="D03")
    assert a._near_rows._held is not None
    a.case = None  # how every way of closing or replacing the open case ends
    assert a._near_rows._held is None

    a = App(home=tmp_path / "sealed", port=PORT, model_check=None)

    def post(path: str, **form: str) -> None:
        a.handle(Request("POST", path, {}, dict(HOST), {"token": a.token, **form}))

    secret = "correct horse battery staple"
    post("/expert", name="Dana Whitfield")
    post("/case/new", name="Sealed", encrypt="1", passphrase=secret, passphrase2=secret)
    a.recovery = None  # the key was written down
    with contextlib.closing(connect(a.case.db)) as c:
        a._near_rows.rows(c)
    assert a._near_rows._held is not None
    post("/case/lock")
    assert a.case is None and a._near_rows._held is None


def test_the_panel_reaches_no_log_no_prompt_and_no_bundle(own_case, tmp_path, caplog, capfd):
    case, c = own_case
    a = App(home=case.db.parent.parent, port=PORT, model_check=None)
    a.open_case(case)
    asked = c.execute("SELECT count(*) FROM model_calls").fetchone()
    with caplog.at_level("DEBUG"):
        page = get(a, "/claim", id="D03")
    said = ("Records near this claim", "What it looked for", "A separate, looser search")
    assert all(x in page for x in said)
    printed = capfd.readouterr()  # what the apps keep in Mabillon.log
    out = tmp_path / "bundle.zip"
    export_bundle(c, out, "expert:Dana Whitfield", counsel_confirmed=True, include="all")
    with zipfile.ZipFile(out) as z:
        bundled = [z.read(n).decode("utf-8", "replace") for n in z.namelist()]
    assert len(bundled) > 1
    # the stored rows include the activity log and every prompt and answer of a model
    for text in (caplog.text, printed.out, printed.err, *c.iterdump(), *bundled):
        assert not any(x in text for x in said)
    assert c.execute("SELECT count(*) FROM model_calls").fetchone() == asked
    # and no code that writes a prompt, a log, a report or a bundle can reach it
    root = Path(records_shown.__file__).parents[2]
    users = {
        f.relative_to(root).as_posix()
        for d in ("core", "ui", "cli")
        for f in (root / d).rglob("*.py")
        if "records_shown" in f.read_text(encoding="utf-8")
    }
    assert users == {"ui/app.py", "ui/pages.py"}

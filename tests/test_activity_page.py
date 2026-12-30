# ruff: noqa: F811  (the case fixtures, imported from test_review_screen)
"""Examiner activity as it is drawn (ui/activity_page.py): what one person opened and decided, how
one claim was reviewed, who else worked on the case, and what every state says when there is little
or nothing to tell. Pages are opened and decisions sent through the app itself, on a clock that
moves only when a test moves it. Synthetic case01 only. The counting is tested in test_visits.py."""

from __future__ import annotations

import csv
import html
import io
import re
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from core.casework.jobs import Job
from core.contracts import EvidenceStatus
from core.report.html import render_report
from core.review import actions, activity
from tests.test_review_screen import (  # noqa: F401 (fixtures)
    PORT,
    audited_case,
    conn,
    db,
    get,
    post,
)
from ui import activity_page
from ui.app import App

START = datetime(2026, 12, 28, 15, 0, tzinfo=UTC)
DANA = "expert:Dana Reyes"
NOT_PROOF = "Time on a page is not proof of reading."


class Screen:
    """One examiner at one screen."""

    def __init__(self, db: Path, now: list[datetime], name: str | None = "Pat Examiner") -> None:
        self.now = now
        self.app = App(db, expert=name, port=PORT)
        self.app.clock = lambda: self.now[0]

    def wait(self, **delta: float) -> None:
        self.now[0] += timedelta(**delta)

    def open(self, path: str, seconds: float = 0, **query: str) -> str:
        """A page opened, and how long it stays open."""
        page = get(self.app, path, **query)
        assert page.status == 200, (path, page.status, page.text[:300])
        self.wait(seconds=seconds)
        return page.text

    def claim(self, cid: str, seconds: float = 0) -> str:
        return self.open("/claim", seconds, id=cid)

    def decide(self, evidence: str, status: str = "accepted", seconds: float = 0) -> None:
        """A decision sent, and the claim's page the form returns to."""
        form = {"id": evidence, "status": status, "reason": "Read in the export."}
        assert post(self.app, "/evidence/decide", **form).status == 303
        assert self.app.flash and self.app.flash[0].startswith("Recorded: "), self.app.flash
        self.claim(evidence.split(":", 3)[2], seconds)

    def activity(self, **query: str) -> str:
        return self.open("/activity", **query)


@pytest.fixture
def now(monkeypatch) -> list[datetime]:
    """The time, for every screen and for the decisions they log."""
    clock = [START]
    monkeypatch.setattr(actions, "_now", lambda given=None: clock[0])
    return clock


@pytest.fixture
def pat(db, now) -> Screen:
    return Screen(db, now)


# ---------------------------------------------------------------- reading a page


def text(markup: str) -> str:
    """HTML as it reads: tags off, entities read, a time's no-break space a plain one."""
    return html.unescape(re.sub(r"<[^>]+>", "", markup)).replace("\u00a0", " ")


def said(page: str) -> str:
    """The page's one sentence, and what stands under it."""
    found = re.search(r"<p class='pl-say'>(.*?)</p>(?:<p class='pl-note'>(.*?)</p>)?", page, re.S)
    assert found and page.count("<p class='pl-say'>") == 1
    return " ".join(text(x) for x in found.groups() if x)


def rows(markup: str) -> list[list[str]]:
    """Every table row's cells, the headings left out."""
    return [
        [text(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        for row in re.findall(r"<tr>(<td.*?)</tr>", markup, re.S)
    ]


def card(page: str) -> str:
    """The one card of rows under the sentence, its fold included."""
    assert page.count("<div class='pl-card'>") == 1
    return page.split("<div class='pl-card'>", 1)[1].split("<div class='pl-end'>", 1)[0]


def fold(page: str, title: str) -> str:
    """What the fold with this title holds."""
    return page.split(f"<summary>{title}</summary>", 1)[1].split("</details>", 1)[0]


def clock(at: datetime) -> str:
    """ "9:35 AM", on this computer's clock."""
    here = at.astimezone()
    return f"{here.hour % 12 or 12}:{here:%M} {'AM' if here.hour < 12 else 'PM'}"


def day(at: datetime) -> str:
    """ "December 28, 2026", on this computer's calendar."""
    here = at.astimezone()
    return f"{here:%B} {here.day}, {here.year}"


def short(at: datetime) -> str:
    here = at.astimezone()
    return f"{here:%b} {here.day}, {here.year}"


def evidence(conn: sqlite3.Connection, claim: str, template: str, record: str) -> str:
    """The item that holds a record for one part of a claim."""
    (found,) = conn.execute(
        "SELECT e.id FROM evidence_items e JOIN assumptions a ON a.id = e.assumption_id"
        " WHERE a.claim_id = ? AND a.template_id = ? AND e.record_id = ?",
        (claim, template, record),
    ).fetchall()
    return found[0]


def one(conn: sqlite3.Connection, sql: str, *values: object) -> None:
    with conn:
        assert conn.execute(sql, values).rowcount == 1


# ---------------------------------------------------------------- the whole case


def test_one_sentence_and_one_row_a_day_agree_with_the_csv(pat, conn):
    pat.claim("C05", 100)
    pat.decide(evidence(conn, "C05", "sender", "msg:item1:Chats!948"), seconds=200)
    pat.claim("C06", 400)
    pat.open("/timeline", 25)
    next_day = pat.now[0] = START + timedelta(days=1)
    pat.claim("C05", 40)
    page = pat.activity()
    # the page left open overnight is not counted
    assert said(page).startswith("You opened 2 of 20 claims and made 1 decision, in 12 min 20 s.")
    assert rows(card(page)) == [
        [short(next_day), "1", "40 s", "None"],
        [short(START), "2", "11 min 40 s", "1"],
    ]
    counted = [
        int(row["seconds_on_page"])
        for row in csv.DictReader(io.StringIO(activity.csv_text(activity.steps(conn))))
        if row["seconds_on_page"] and not row["note"]
    ]
    assert sum(counted) == 12 * 60 + 20  # the CSV's own times add up to the sentence
    claims = {row[0]: row[1:] for row in rows(fold(page, "Claim by claim"))}
    assert len(claims) == 20 and claims["C05"][1:] == ["5 min 40 s", "1"]
    assert claims["C05"][0].endswith(clock(START)) and claims["C06"][1:] == ["6 min 40 s", "None"]
    assert claims["C07"] == ["Not opened", "", ""]


def test_a_time_from_an_hour_on_is_in_minutes_that_add_up(pat):
    for hours, (cid, minutes, seconds) in enumerate(
        (("C01", 29, 50), ("C02", 29, 50), ("C03", 0, 20))
    ):
        pat.now[0] = START + timedelta(days=hours)
        pat.claim(cid, minutes * 60 + seconds)
        pat.claim("C04", 25)
        pat.open("/claims", 3 * 3600)
    page = pat.activity()
    assert "in 1 h 1 min." in said(page)
    times = [row[2] for row in rows(card(page))]
    assert times == ["1 min", "30 min", "30 min"]


def test_claims_not_opened_are_links_to_open_them(pat, conn):
    ids = [cid for (cid,) in conn.execute("SELECT id FROM claims ORDER BY id")]
    pat.claim(ids[0], 5)
    page = pat.activity()
    note = page.split("<p class='pl-note'>", 1)[1].split("</p>", 1)[0]
    assert text(note) == f"Not opened yet: {', '.join(ids[1:11])} and 9 more. {NOT_PROOF}"
    assert note.count("<a href='/claim?id=") == 10
    assert "<a href='/activity?claims=1#claims'>9 more</a>" in note
    assert "<details id='claims' open><summary>Claim by claim</summary>" in pat.activity(claims="1")
    for cid in ids[1:8]:
        pat.claim(cid, 5)
    note = said(pat.activity())  # twelve are named one by one
    assert f"Not opened yet: {', '.join(ids[8:])}. {NOT_PROOF}" in note and "more" not in note
    for cid in ids[8:]:
        pat.claim(cid, 5)
    assert said(pat.activity()) == (
        "You opened all 20 claims and made no decisions, in 1 min 40 s. " + NOT_PROOF
    )


def test_before_anything_is_opened_it_says_where_to_start(pat):
    page = pat.activity()
    assert said(page) == (
        "You have not opened a claim yet. What you open and decide is added up here. "
        "Start with Claims."
    )
    assert "<a href='/claims'>Claims</a>" in page and "<div class='pl-card'>" not in page
    pat.wait(seconds=30)
    pat.open("/timeline", 90)
    page = pat.activity()
    assert "You have not opened a claim yet. You spent 2 min on other pages." in said(page)
    assert rows(card(page)) == [[short(START), "None", "2 min", "None"]]


def test_a_case_without_claims_points_at_its_files(tmp_path, now):
    from core.db import connect
    from tests.test_visits import SCHEMA

    empty = connect(tmp_path / "case.db")
    empty.executescript(SCHEMA.read_text(encoding="utf-8"))
    pat = Screen(tmp_path / "case.db", now)
    page = pat.activity()
    assert said(page).startswith("This case has no claims yet.")
    assert "Start with <a href='/setup'>the files</a>." in page
    assert "Claim by claim" not in page and "Not opened yet" not in page
    # proposed claims that were opened, and then went with their document
    pat.wait(seconds=1)
    gone = {"id": "claim:para:0123456789abcdef:1:4:1"}
    activity.record_view(empty, now[0], pat.app.actor, "/claim", session="s", query=gone)
    empty.close()
    page = pat.activity()
    assert said(page).startswith("You opened 1 claim no longer in the case and made no decisions.")
    assert "The days also count" not in page  # it is all they count, and the sentence says so


def test_with_no_name_it_asks_for_one_and_counts_nothing_as_yours(db, conn, now):
    nobody, dana = Screen(db, now, None), Screen(db, now, "Dana Reyes")
    nobody.claim("C05", 12)
    dana.claim("C06", 20)
    page = nobody.activity()
    assert said(page) == "Enter your name to see your own activity."
    form = page.split("<form method='post' action='/expert'", 1)[-1].split("</form>", 1)[0]
    assert "aria-label='Your name'" in form and ">Start reviewing</button>" in form
    # the choice for the report goes on the record with a name: it says how it stands, no more
    assert "This activity is not in the report. Once included, anyone who reads" in page
    assert 'action="/activity/report"' not in page
    assert "<div class='pl-card'>" not in page and "Claim by claim" not in page
    assert text(page).count("Dana Reyes opened this case") == 1
    link = "<a href='/activity?who=viewer%3Aunnamed'>1 page</a> was opened with no name entered"
    assert link in page
    unnamed = nobody.activity(who=activity.UNNAMED)
    # no end is known: Dana's page was the next one, on another screen
    assert said(unnamed) == f"1 of 20 claims was opened with no name entered. {NOT_PROOF}"
    assert "Back to <a href='/activity'>your own activity</a>" in unnamed
    claim = nobody.activity(claim="C05")
    assert said(claim) == "Enter your name to see how you reviewed this claim."
    assert "Somebody with no name entered opened the claim." in text(claim)


def test_pages_opened_before_a_name_was_entered_are_shown_apart(db, now, pat):
    nobody = Screen(db, now, None)
    nobody.claim("C05", 12)
    nobody.open("/claims", 8)
    pat.claim("C06", 10)
    page = pat.activity()
    assert said(page).startswith("You opened 1 of 20 claims")
    assert "<a href='/activity?who=viewer%3Aunnamed'>2 pages</a>" in page
    theirs = pat.activity(who=activity.UNNAMED)
    assert said(theirs) == f"1 of 20 claims was opened with no name entered, in 12 s. {NOT_PROOF}"
    assert "<title>Examiner activity: no name entered" in theirs
    of = pat.activity(claim="C05", who=activity.UNNAMED)
    assert said(of).startswith("Opened once with no name entered, on ")
    of = pat.activity(claim="C06", who=activity.UNNAMED)
    assert said(of) == "Nobody without a name has opened this claim."


def test_another_persons_activity_is_shown_alone(db, now, pat, conn):
    dana = Screen(db, now, "Dana Reyes")
    pat.claim("C05", 40)
    dana.claim("C06", 20)
    dana.claim("C07", 30)
    pat.claim("C05", 40)
    page = pat.activity()
    who = "/activity?who=expert%3ADana%20Reyes"
    assert f"<a href='{who}'>Dana Reyes</a> opened this case too" in page
    assert said(page).startswith("You opened 1 of 20 claims")
    hers = pat.activity(who=DANA)
    # her last page closed with her screen: no end is known, so it is not counted
    assert said(hers) == (
        f"Dana Reyes opened 2 of 20 claims and made no decisions, in 20 s. {NOT_PROOF}"
    )
    assert "<title>Examiner activity: Dana Reyes" in hers
    assert [row[0] for row in rows(fold(hers, "Claim by claim"))] == ["C06", "C07"]
    assert "The other 18 claims were not opened." in hers
    assert f"<a href='{who}&amp;claim=C06'>C06</a>" in hers
    assert "Back to <a href='/activity'>your own activity</a>" in hers
    # the switch comes back to her page
    r = post(pat.app, "/activity/report", include="1", next=who)
    assert (r.status, r.header("Location")) == (303, who) and activity.in_report(conn)
    claim = pat.activity(claim="C06", who=DANA)
    assert said(claim).startswith("Dana Reyes opened it once, on ")
    assert f"<a href='{who}&amp;claims=1#claims'>Examiner activity</a>" in claim
    mine = pat.activity(claim="C06")
    assert said(mine) == "You have not opened this claim."
    assert "Dana Reyes opened the claim." in text(fold(mine, "What others did on this claim"))


def test_a_claim_or_a_person_the_case_does_not_have(pat):
    pat.claim("C05", 5)
    page = pat.activity(claim="C99")
    assert "No such claim in this case." in page and "C99" not in page
    assert said(page).startswith("You opened 1 of 20 claims")  # the page it lands on is yours
    for query in ({}, {"claim": "C05"}):  # a claim's page would show your own review of it
        page = pat.activity(who="expert:Smith and Jones", **query)
        assert "Nobody by that name has worked on this case." in page and "Smith" not in page
        assert said(page).startswith("You opened 1 of 20 claims")


@pytest.mark.parametrize("name", ["The Leader", "Deleted Guilty", "<b>Dana</b>", "expert", "A:B"])
def test_a_name_is_shown_as_it_was_typed(db, now, pat, name):
    """A page is refused when it holds one of Mabillon's own forbidden words outside a citation,
    and the browser's title cannot cite."""
    Screen(db, now, name).claim("C05", 10)
    pat.claim("C06", 10)
    for query in ({}, {"who": f"expert:{name}"}, {"claim": "C05"}):
        page = pat.activity(**query)
        assert "<b>Dana" not in page and name in text(page), query
    assert "Leader" not in pat.activity(who="expert:The Leader").split("</title>", 1)[0]


def test_what_is_not_counted_is_named_with_its_length(pat):
    pat.claim("C06", 45 * 60)
    pat.claim("C05", 40)
    page = pat.activity()
    counted = text(fold(page, "How time is counted"))
    on = day(START).rpartition(",")[0]
    assert f"so it is not counted: 45 min on C06, {on}." in counted
    claims = {row[0]: row[1:] for row in rows(fold(page, "Claim by claim"))}
    assert claims["C06"][1:] == ["Not counted", "None"]
    assert said(pat.activity(claim="C06")).endswith(
        "No decisions. 45 min are not counted, because they may include time away."
    )
    for hours in range(5):  # five more are three by name and the rest together
        pat.claim("C07", 3600 * (hours + 1))
        pat.claim("C08", 5)
    counted = text(fold(pat.activity(), "How time is counted"))
    assert "; 3 h 0 min on C07" in counted and "; 2 more, 9 h 0 min in all. Nor" in counted
    assert "on C08" not in counted


def test_a_page_whose_end_is_not_known_says_so(db, now, pat):
    pat.claim("C05", 40)
    again = Screen(db, now)  # Mabillon was closed on C05 and opened again
    page = again.activity()
    assert said(page).startswith("You opened 1 of 20 claims and made no decisions. Not opened yet:")
    assert rows(card(page)) == [[short(START), "1", "No end time", "None"]]
    claims = {row[0]: row[1:] for row in rows(fold(page, "Claim by claim"))}
    assert claims["C05"][1:] == ["No end time", "None"]
    assert "Nor is a page with no end time (1 here): Mabillon was closed on it" in page
    assert said(again.activity(claim="C05")).endswith(
        "No decisions. One page has no end time, so it is not counted."
    )


def test_older_days_are_in_a_fold_under_the_newest(pat):
    for days in range(16):
        pat.now[0] = START + timedelta(days=days)
        pat.claim("C05", 60)
        pat.open("/claims", 1)
    page = pat.activity()
    newest, older = card(page).split("<details><summary>2 earlier days</summary>", 1)
    assert len(rows(newest)) == 14 and len(rows(older)) == 2
    assert rows(newest)[0][0] == short(START + timedelta(days=15))
    assert rows(older)[-1][0] == short(START)
    assert "A claim opened on two days counts on both." in page


def test_it_says_where_the_reports_own_numbers_are_higher_only_when_they_are(db, now, pat, conn):
    pat.claim("C05", 40)
    pat.open("/claims", 5)
    assert "its numbers are higher" not in pat.activity()
    pat.decide(evidence(conn, "C05", "sender", "msg:item1:Chats!948"), seconds=10)
    pat.decide(evidence(conn, "C05", "sender", "msg:item1:Chats!947"), seconds=10)
    line = "The report counts a claim as opened again after each decision, so its numbers are"
    assert line in pat.activity()
    Screen(db, now, "Dana Reyes").claim("C05", 40)
    both = (
        "The report adds everyone's pages together and counts a claim as opened again after each "
        "decision, so its numbers are higher."
    )
    assert both in pat.activity()
    # and so they are: the report's own table, on the same trail
    post(pat.app, "/activity/report", include="1")
    table = render_report(conn).split("<h2>Examiner activity</h2>", 1)[1].split("</table>", 1)[0]
    c05 = next(row for row in rows(table.replace('<tr class="', "<tr><")) if row[:1] == ["C05"])
    assert c05[1] == "4"  # one visit of yours, and one of hers


def test_a_claim_that_left_the_case_keeps_what_was_done_on_it(pat, conn):
    pat.claim("C05", 40)
    pat.claim("C06", 30)
    assert post(pat.app, "/claim/edit", claim="C06", status="removed").status == 303
    pat.open("/claims", 5)
    page = pat.activity()
    assert said(page).startswith("You opened 1 of 19 claims")
    assert "The days also count 1 claim no longer in the case." in page
    last = rows(fold(page, "Claim by claim"))[-1]
    assert last[0] == "C06, removed" and last[2] == "30 s"
    claim = pat.activity(claim="C06")
    assert "This claim is no longer in the case." in said(claim)
    assert "You removed the claim." in text(fold(claim, "For the record"))


def test_a_claim_gone_with_its_document_has_no_name_left(pat, conn):
    """The log keeps only its id, which is no name: it stands under For the record."""
    gone = "claim:para:0123456789abcdef:1:4:1"
    with conn:
        activity.record_view(
            conn, pat.now[0], pat.app.actor, "/claim", session="s", query={"id": gone}
        )
    pat.wait(seconds=5)
    pat.claim("C05", 5)
    page = pat.activity()
    assert "The days also count 1 claim no longer in the case." in page
    assert rows(fold(page, "Claim by claim"))[-1][0] == "Removed claim"
    assert gone not in text(page)
    claim = pat.activity(claim=gone)
    assert "<h1>Removed claim</h1>" in claim and "Go to" not in claim
    before, kept = text(claim).split("For the record", 1)
    assert gone not in before and f"In the Audit log and the CSV this claim is {gone}." in kept


# ---------------------------------------------------------------- one claim


def test_how_a_claim_was_reviewed(pat, conn):
    """The accepted picture: a line a decision, said once when every line did the same, and each
    line only what differs from the one above."""
    where = {"one": "msg:item1:Chats!1013", "two": "msg:item2:Chats!905"}
    items = [
        ("sender", where["one"]),
        ("sender", where["two"]),
        ("record_time", where["one"]),
        ("record_time", where["two"]),
        ("meaning", where["one"]),
        ("meaning", where["two"]),
        ("meaning", "msg:item1:Chats!1014"),
    ]
    quoted = "lets meet monday 8pm. lot behind kings plaza"
    held = {
        (template, record): found
        for found, template, record, words in conn.execute(
            "SELECT e.id, a.template_id, e.record_id, a.text FROM evidence_items e"
            " JOIN assumptions a ON a.id = e.assumption_id WHERE a.claim_id = 'C07'"
        )
        if template == "meaning" or quoted in words
    }
    one(  # the tests' case has no entry for the person its claims call person:reyes
        conn,
        "INSERT INTO persons (id, name, created_by) VALUES ('person:reyes', 'Reyes', ?)",
        pat.app.actor,
    )
    pat.claim("C07", 60)
    times = []
    for item in items:
        times.append(clock(pat.now[0]))
        pat.decide(held[item], seconds=60)
    pat.open("/claims")
    page = pat.activity(claim="C07")
    assert "<h1>C07</h1>" in page
    opened = f"Opened once, on {day(START)}, at {clock(START)}."
    assert said(page) == f"{opened} 7 decisions on 3 records in 8 min."
    assert "<th>Accepted as support for</th>" in card(page) and ">Row</th>" in card(page)
    assert rows(card(page)) == [
        [times[0], f"\u201c{quoted}\u201d was sent by Reyes", "1013"],
        [times[1], "The same, on the other phone", "905"],
        [times[2], "It was sent on March 6, 2026", "1013"],
        [times[3], "The same, on the other phone", "905"],
        [times[4], "\u201cok works\u201d means what the claim says it means", "1013"],
        [times[5], "The same, on the other phone", "905"],
        [times[6], "The same, for the next message", "1014"],
    ]
    assert "<a href='/claim?id=C07'>claim C07</a>" in page
    assert "The reasons given are in the <a href='/log'>Audit log</a>" in page


def test_each_decision_keeps_its_entry_its_file_and_row_and_its_tier(pat, conn):
    item = evidence(conn, "C05", "sender", "msg:item1:Chats!948")
    pat.claim("C05", 40)
    pat.decide(item, seconds=5)
    page = pat.activity(claim="C05")
    kept = fold(page, "For the record")
    seq, at = conn.execute(
        "SELECT seq, at_utc FROM audit_log WHERE action = 'evidence.decide'"
    ).fetchone()
    here = datetime.fromisoformat(at).astimezone()
    (row,) = rows(kept)
    assert row[0] == str(seq) and f"{here:%M:%S}" in row[1] and row[2] == "Accepted as support"
    assert row[3] == "item1.xlsx, Chats sheet, Excel row 948" and row[4] == "confirmed"
    listed = len(
        conn.execute(
            "SELECT DISTINCT e.record_id FROM evidence_items e JOIN assumptions a"
            " ON a.id = e.assumption_id WHERE a.claim_id = 'C05'"
        ).fetchall()
    )
    shown = int(re.search(r"The claim listed (\d+) records?\.", text(kept))[1])
    assert 0 < shown <= listed
    assert "Mabillon cannot tell which of them were looked at." in kept
    assert "Accepted records are confirmed by an expert: that is not a verdict." in kept
    assert "Times here are this computer's clock, " in kept
    # the tier is the record's now, not what it was at the decision
    pat.decide(item, "dismissed")
    tiers = [row[4] for row in rows(fold(pat.activity(claim="C05"), "For the record"))]
    assert len(set(tiers)) == 1 and tiers[0] != "confirmed"


def test_a_list_longer_than_the_log_keeps_is_counted_as_a_floor(pat, conn):
    many = [f"ev:{n}" for n in range(activity.MAX_LISTED + 1)]
    here = {"id": "C05"}
    activity.record_view(
        conn, pat.now[0], pat.app.actor, "/claim", session="s", query=here, listed=many
    )
    kept = text(fold(pat.activity(claim="C05"), "For the record"))
    assert f"The claim listed at least {activity.MAX_LISTED} records." in kept


def test_what_was_decided_is_said_in_words(pat, conn):
    first = evidence(conn, "C05", "sender", "msg:item1:Chats!948")
    other = evidence(conn, "C05", "sender", "msg:item1:Chats!947")
    pat.claim("C05", 40)
    pat.decide(first, seconds=5)
    assert "1 record accepted in 45 s." in said(pat.activity(claim="C05"))
    pat.decide(other, "dismissed", seconds=5)
    page = pat.activity(claim="C05")
    assert "1 record accepted and 1 dismissed in " in said(page)
    assert "<th>Decision</th>" in card(page)  # they differ, so each line says its own
    assert [row[1].split(":")[0] for row in rows(card(page))] == [
        "Accepted as support",
        "Dismissed, though labeled irrelevant",
    ]
    pat.decide(first, "open", seconds=5)
    page = pat.activity(claim="C05")
    assert "3 decisions on 2 records in " in said(page)
    assert rows(card(page))[-1][1].startswith("Reopened as support: ")
    post(pat.app, "/verdict", claim="C05", action="confirm", note="")
    post(
        pat.app, "/verdict", claim="C05", action="override", verdict="contradicted", note="Reads x."
    )
    pat.claim("C05", 5)
    page = pat.activity(claim="C05")
    assert "5 decisions in " in said(page) and "Reads x." not in page
    assert [row[1:] for row in rows(card(page))[-2:]] == [
        ["Confirmed the verdict unproven", ""],
        ["Set the verdict to contradicted", ""],
    ]


def test_when_a_claim_was_opened(pat, conn):
    pat.claim("C05", 40)
    pat.open("/claims", 60)
    later = pat.now[0]
    pat.claim("C05", 40)
    pat.open("/claims", 60)
    page = pat.activity(claim="C05")
    twice = f"Opened twice on {day(START)}, first at {clock(START)}, last at {clock(later)}."
    assert said(page) == f"{twice} No decisions, in 1 min 20 s."
    assert "<div class='pl-card'>" not in page and "The reasons given" not in page
    assert "Opened December" not in text(fold(page, "For the record"))  # both are in the sentence
    third = pat.now[0] = START + timedelta(days=2)
    pat.claim("C05", 40)
    pat.open("/claims")
    page = pat.activity(claim="C05")
    assert said(page).startswith(
        f"Opened 3 times, first on {day(START)}, at {clock(START)}, last on {day(third)}, "
        f"at {clock(third)}."
    )
    assert (
        f"Opened {day(START).rpartition(',')[0]}, {clock(START)} and {clock(later)}; "
        f"{day(third).rpartition(',')[0]}, {clock(third)}."
    ) in text(fold(page, "For the record"))


def test_a_decision_made_without_opening_the_claim(pat, conn):
    """From the command line, or a script: the time on the claim's pages is not the time it took."""
    item = evidence(conn, "C05", "sender", "msg:item1:Chats!948")
    actions.decide_evidence(conn, item, EvidenceStatus.ACCEPTED, pat.app.actor, "Read.")
    page = pat.activity(claim="C05")
    assert said(page) == "You have not opened this claim. 1 record accepted."
    assert rows(card(page))[0][0] == f"{short(START)}, {clock(START)}"
    pat.now[0] = START + timedelta(days=1)
    pat.claim("C05", 11)
    pat.open("/claims")
    assert said(pat.activity(claim="C05")).endswith(" 1 record accepted, and 11 s on its pages.")
    assert said(pat.activity(claim="C06")) == "You have not opened this claim."


def test_a_record_opened_on_its_own_page(pat, conn):
    item = evidence(conn, "C05", "sender", "msg:item1:Chats!948")
    pat.open("/evidence", 25, id=item)
    pat.open("/claims")
    page = pat.activity(claim="C05")
    assert said(page) == (
        "You have not opened this claim. One of its records was opened on a page of its own. "
        "No decisions, in 25 s."
    )
    assert (
        "Opened on a page of its own: item1.xlsx, Chats sheet, Excel row 948, "
        f"{day(START).rpartition(',')[0]}, {clock(START)}."
    ) in text(fold(page, "For the record"))
    claims = {row[0]: row[1:] for row in rows(fold(pat.activity(), "Claim by claim"))}
    assert claims["C05"] == ["Only its records", "25 s", ""]


def test_a_claims_other_steps_and_what_others_did_are_said_in_words(db, now, pat, conn):
    dana = Screen(db, now, "Dana Reyes")
    pat.claim("C05", 5)
    post(pat.app, "/claim/edit", claim="C05", status="edited", text="PETROV wrote it.")
    for record in ("msg:item1:Chats!947", "msg:item1:Chats!949"):
        dana.decide(evidence(conn, "C05", "sender", record), "dismissed", seconds=5)
    dana.decide(evidence(conn, "C05", "record_time", "msg:item1:Chats!949"), "dismissed")
    page = pat.activity(claim="C05")
    kept = text(fold(page, "For the record"))
    assert (
        f"{day(START).rpartition(',')[0]}, {clock(START + timedelta(seconds=5))}: You reworded"
        in kept
    )
    others = text(fold(page, "What others did on this claim"))
    assert "eval-gold-claims added the claim." in others
    began, ended = (clock(START + timedelta(seconds=s)) for s in (5, 15))
    assert began == ended  # in one minute: said once
    did = "Dana Reyes dismissed 2 records in 3 decisions and opened the claim."
    assert f"{day(START).rpartition(',')[0]}, {began}: {did}" in others
    assert "Pat Examiner" not in others and "PETROV wrote it" not in kept + others
    pat.wait(hours=1)
    dana.claim("C05")
    later = clock(pat.now[0])
    others = text(fold(pat.activity(claim="C05"), "What others did on this claim"))
    assert f"{began} to {later}: {did}" in others  # the day's steps, first to last


def test_the_zone_is_named_wherever_a_time_is(db, now, pat):
    """Once on a claim's page: in its last fold, whoever's steps the times are."""
    zone = "Times here are this computer's clock, "
    for query, title in (
        ({}, "What others did on this claim"),  # nothing of yours to keep for the record
        ({"who": "expert:eval-gold-claims"}, "For the record"),
    ):
        page = pat.activity(claim="C09", **query)
        assert page.count(zone) == 1 and zone in fold(page, title), query
    pat.claim("C09", 5)
    page = pat.activity(claim="C09")
    assert page.count(zone) == 1 and zone in fold(page, "For the record")
    page = Screen(db, now, None).activity(claim="C09")
    assert page.count(zone) == 1 and zone in fold(page, "What others did on this claim")


def test_a_claim_named_by_its_paragraph(pat, conn):
    (para, claim_type) = conn.execute(
        "SELECT paragraph_id, claim_type FROM claims WHERE id = 'C05'"
    ).fetchone()
    cid = f"claim:{para}:1"
    one(conn, "UPDATE govdoc_paragraphs SET label = '4' WHERE id = ?", para)
    with conn:
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status)"
            " VALUES (?, ?, 'PETROV met REYES.', ?, 'accepted')",
            (cid, para, claim_type),
        )
    pat.claim(cid, 40)
    page = pat.activity()
    claims = {row[0]: row[1:] for row in rows(fold(page, "Claim by claim"))}
    assert claims["\u00b64.1"][1:] == ["40 s", "None"] and cid not in text(page)
    claim = pat.activity(claim=cid)
    assert "<h1>\u00b64.1</h1>" in claim and "claim \u00b64.1</a>" in claim
    before, kept = text(claim).split("For the record", 1)
    assert cid not in before and f"this claim is {cid}." in kept


def test_a_claim_that_quotes_a_word_mabillon_never_says(pat, conn):
    """The document's words are cited where the page prints them, or the whole page is refused."""
    item = evidence(conn, "C05", "sender", "msg:item1:Chats!948")
    was, loud = "need 2 more by friday", "<i>the leader</i> deleted it"
    one(conn, "UPDATE claims SET text = replace(text, ?, ?) WHERE id = 'C05'", was, loud)
    for column in ("text", "params_json"):
        one(
            conn,
            f"UPDATE assumptions SET {column} = replace({column}, ?, ?)"  # noqa: S608
            " WHERE id = (SELECT assumption_id FROM evidence_items WHERE id = ?)",
            *(was, loud, item),
        )
    pat.claim("C05", 5)
    pat.decide(item, seconds=5)
    page = pat.activity(claim="C05")
    assert "<i>the leader" not in page
    assert rows(card(page))[0][1].startswith(f"\u201c{loud}\u201d was sent by ")


def test_a_person_the_case_has_no_entry_for_is_not_an_id(pat, conn):
    item = evidence(conn, "C05", "sender", "msg:item1:Chats!948")
    assert not conn.execute("SELECT 1 FROM persons WHERE id = 'person:petrov'").fetchall()
    pat.claim("C05", 5)
    pat.decide(item)
    line = rows(card(pat.activity(claim="C05")))[0][1]
    assert line.endswith("\u201d was sent by petrov (no entry in this case)")


def test_many_decisions_on_one_claim_fold_after_sixty(pat, conn):
    items = [
        cid
        for (cid,) in conn.execute(
            "SELECT e.id FROM evidence_items e JOIN assumptions a ON a.id = e.assumption_id"
            " WHERE a.claim_id = 'C07' ORDER BY a.id, e.locator"
        )
    ]
    assert len(items) > 61
    pat.claim("C07", 5)
    for item in items[:62]:
        actions.decide_evidence(conn, item, EvidenceStatus.ACCEPTED, pat.app.actor, "Read.")
    shown, folded = card(pat.activity(claim="C07")).split(
        "<details><summary>2 more decisions</summary>", 1
    )
    assert len(rows(shown)) == 60 and len(rows(folded)) == 2
    assert not rows(folded)[0][1].startswith("The same")  # a fold's first line reads by itself


# ---------------------------------------------------------------- what holds on every page


def test_the_page_has_one_heading_and_no_ids_in_its_sentences(db, now, pat, conn):
    Screen(db, now, "Dana Reyes").claim("C06", 5)
    pat.claim("C05", 5)
    pat.decide(evidence(conn, "C05", "sender", "msg:item1:Chats!948"), seconds=5)
    for query in ({}, {"claims": "1"}, {"claim": "C05"}, {"claim": "C06"}, {"who": DANA}):
        page = pat.activity(**query)
        main = page.split("<main>", 1)[1]
        assert re.findall(r"<h[1-6]", main) == ["<h1"], query
        words = text(main)
        assert not re.search(r"(?:ev|asm|msg|person|expert|dev|acct):\S", words), query
        assert "\u2014" not in words and "!" not in words.replace("Chats!", ""), query
        assert "/evidence?id=" not in main, query  # it lists no record of its own


def test_while_an_audit_runs_the_page_reads_and_its_switch_works(pat, conn):
    pat.claim("C05", 5)
    pat.app.jobs.current = Job("audit", pat.app.case.db, done=5, total=20)
    page = pat.activity()
    assert "5 of 20" in text(page)  # the bar says that it runs
    assert said(page).startswith("You opened 1 of 20 claims and made no decisions, in 5 s.")
    post(pat.app, "/activity/report", include="1")
    assert activity.in_report(conn) and "This activity is in the report." in pat.activity()


@pytest.mark.parametrize(
    ("name", "minutes", "said_"),
    [
        ("EST", -300, "Eastern Standard Time"),
        ("CDT", -300, "Central Daylight Time"),
        ("CST", -360, "Central Standard Time"),
        ("CST", 480, "CST (UTC+08:00)"),  # China's, not Chicago's
        ("UTC", 0, "UTC"),
        ("IST", 330, "IST (UTC+05:30)"),
        ("NST", -210, "NST (UTC-03:30)"),
        ("-03", -180, "UTC-03:00"),  # a zone with no name of its own
        ("Eastern Standard Time", -300, "Eastern Standard Time"),  # as Windows names it
    ],
)
def test_the_time_zone_is_named_in_full(name, minutes, said_):
    at = datetime(2026, 12, 28, 9, 0, tzinfo=timezone(timedelta(minutes=minutes), name))
    assert activity_page._zone(at) == said_
    assert activity_page._clock([None, at]) == f"Times here are this computer's clock, {said_}."


def test_both_names_are_given_when_the_clocks_changed_in_between():
    est, edt = timezone(timedelta(hours=-5), "EST"), timezone(timedelta(hours=-4), "EDT")
    times = [datetime(2026, 10, 30, 9, tzinfo=edt), datetime(2026, 11, 3, 9, tzinfo=est)]
    assert "Eastern Daylight Time or Eastern Standard Time." in activity_page._clock(times)

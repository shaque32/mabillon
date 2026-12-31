"""Gaps in the records (/gaps): one sentence with the finding, the gaps on dates the document names
first, and all a gap rests on one step away. A gap never shows that nothing was sent, so that
limit and what the files cover stay in view in every state a case can be in, and every gap and
number is the one the report prints as a quiet stretch. The scripted demo, and copies of it with a
few rows changed; synthetic data only."""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

import pytest

from core.casework import cases
from core.casework.jobs import Job
from core.db import connect
from core.enrich.records import TEXTS_APART
from core.report import timeline as report
from core.report.fmt import e, q
from core.timeline.gaps import MIN_EXPECTED, Gap, Strip, strips
from core.timeline.records import CaseRecords
from core.timeline.settings import Settings
from eval import demo
from ui import gaps_chart, gaps_page, gaps_rows, timeline_rows
from ui.app import App, Request

PORT = 8767
HOST = {"host": f"127.0.0.1:{PORT}"}
CURATED = (
    "Both phone files are curated reports, so a gap may only be what their makers left out. "
    "The full extractions would show it: open the request letter."
)


@pytest.fixture(scope="module")
def made(tmp_path_factory) -> Path:  # noqa: ANN001
    """The demo case's folder. Nothing writes to it: a test that changes a case takes a copy."""
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    return Path(case.db).parent


def _open(home: Path, expert: str | None = None) -> App:
    (case,) = cases.list_cases(home)
    app = App(home=home, port=PORT, expert=expert, model_check=None)
    app.open_case(case)
    return app


@pytest.fixture(scope="module")
def app(made: Path) -> App:
    return _open(made.parent)


@pytest.fixture()
def changed(made: Path, tmp_path: Path) -> Callable[..., App]:
    """A copy of the demo after some SQL, open in an app of its own."""

    def copy(*statements: str, expert: str | None = None) -> App:
        home = tmp_path / f"copy{len(list(tmp_path.iterdir()))}"
        shutil.copytree(made, home / "case")
        conn = sqlite3.connect(home / "case" / "case.db")
        for sql in statements:
            conn.execute(sql)
        conn.commit()
        conn.close()
        return _open(home, expert)

    return copy


@pytest.fixture(scope="module")
def views(app: App) -> report.Views:
    conn = connect(app._open().db)
    try:
        return report.compute(conn, Settings())
    finally:
        conn.close()


def _add(app: App, table: str, like: str, *rows: dict[str, str]) -> None:
    """Rows added to a changed case: each a copy of the first row `like` finds, with its own
    values for some columns."""
    conn = sqlite3.connect(app._open().db)
    found = conn.execute(f"SELECT * FROM {table} WHERE {like} LIMIT 1")
    row = dict(zip([c[0] for c in found.description], found.fetchone(), strict=True))
    marks = ",".join("?" * len(row))
    conn.executemany(
        f"INSERT INTO {table} VALUES ({marks})", [tuple((row | new).values()) for new in rows]
    )
    conn.commit()
    conn.close()


def _gaps(app: App, s: Settings | None = None) -> list[Gap]:
    """The gaps of a changed case, as the report finds them."""
    conn = connect(app._open().db)
    try:
        return report.compute(conn, s or Settings(), rows=False).gaps
    finally:
        conn.close()


def _get(app: App, path: str = "/gaps") -> str:
    r = app.handle(Request("GET", path, {}, dict(HOST)))
    assert r.status == 200, r.text
    return r.body.decode()


def _save(app: App, **fields: str) -> str:
    """Send this page's form; the way back."""
    f = {"token": app.token, "next": "/gaps", **fields}
    r = app.handle(Request("POST", "/timeline/settings", {}, dict(HOST), f))
    assert r.status == 303
    return r.header("Location") or ""


def _said(page: str) -> str:
    return _words(page.split("<p class='pl-say'>", 1)[1].split("</p>", 1)[0])


def _words(markup: str) -> str:
    """Markup as the reader sees it: tags off, entities read, spaces collapsed."""
    words = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())
    return re.sub(r"([(\u201c]) ", r"\1", re.sub(r" ([,.;:)\u201d])", r"\1", words))


class _InView(HTMLParser):
    """What shows before anything is opened: of a closed fold, its own line only."""

    def __init__(self) -> None:
        super().__init__()
        self.seen: list[str] = []
        self._closed: list[bool] = []  # the folds around this point, outermost first
        self._line = 0  # the fold whose line this is, counted from the outermost

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "details":
            self._closed.append("open" not in dict(attrs))
        elif tag == "summary":
            self._line = len(self._closed)

    def handle_endtag(self, tag: str) -> None:
        if tag == "details":
            self._closed.pop()
        elif tag == "summary":
            self._line = 0

    def handle_data(self, data: str) -> None:
        first = self._closed.index(True) + 1 if True in self._closed else 0
        if not first or self._line == first == len(self._closed):
            self.seen.append(data)


def _in_view(page: str) -> str:
    parser = _InView()
    parser.feed(page.split("<main", 1)[1])
    return _words(" ".join(html.escape(x) for x in parser.seen))


def _fold(page: str, line: str) -> str:
    """What one of the folds at the end of the page holds, by the start of its line."""
    end = page.split("<div class='pl-end'>", 1)[1]
    folds = re.split(r"<details(?: id='shortest'(?: open)?)?><summary>", end)  # not one inside
    (held,) = [x for x in folds if x.startswith(line)]
    return held.split("</summary>", 1)[1]


def _opened(page: str, g: Gap) -> str:
    """What a gap's row holds."""
    rest = page.split(f"<div class='in' id='{gaps_rows.gap_id(g)}'>", 1)[1]
    return re.split(r"<details class='gap-(?:row|more)'>|<h2>|</section>", rest, maxsplit=1)[0]


def _line(page: str, g: Gap) -> str:
    """A gap's row as it reads before it is opened."""
    before = page.split(f"<div class='in' id='{gaps_rows.gap_id(g)}'>", 1)[0]
    return _words(before.rsplit("<details class='gap-row'>", 1)[1])


def _wide(views: report.Views) -> list[Gap]:
    """The gaps the report prints one by one."""
    return [g for g in views.gaps if g.series.scope != "thread"]


# ---------------------------------------------------------------- the finding and the list


def test_the_page_opens_with_one_finding_the_limits_and_the_gaps_on_named_dates_first(app) -> None:
    shown = _in_view(_get(app))
    finding = (
        "Gaps in the records 8 stretches of 3 days or more have no messages in one app. 5 are on "
        f"dates the document names. {report.NOT_FOUND} On dates the document names WhatsApp, "
        "Apple iPhone 13 March 19 to 24 4 days 10 h WhatsApp, Samsung Galaxy S22 March 19 to 24 "
        "4 days 10 h Telegram, Apple iPhone 13 March 6 to 10 4 days"
    )
    assert finding in shown
    assert "On other dates Telegram, Samsung Galaxy S22 February 18 to 24 5 days 18 h" in shown
    assert shown.endswith(
        f"{CURATED} Every day on a chart 33 gaps inside single conversations Shortest gap to "
        "list: 3 days For the record"
    )


def test_every_quiet_stretch_of_the_report_is_a_row_with_what_when_and_how_long(app, views) -> None:
    page = _get(app)
    ids = [gaps_rows.gap_id(g) for g in views.gaps]
    assert len(set(ids)) == len(ids) == 41 == page.count("<details class='gap-row'>")
    for g in views.gaps:
        a, b, line = g.before.local(), g.after.local(), _line(page, g)
        length = report.fmt_delta(g.seconds)
        assert line.endswith(f" to {b:%B} {b.day} {length}" if a.month != b.month else length)
        assert f"{a:%B} {a.day} to " in line
        what = {"app": g.series.app, "thread": g.series.thread}[g.series.scope]
        assert line.startswith(f"{what}{',' if g.series.scope == 'app' else ''} ")
        # when it starts and ends, to the second, on the row's own line to its source
        exact = [f"{t.hour % 12 or 12}:{t:%M:%S} {t:%p}" for t in (a, b)]
        source = _words(_opened(page, g).split("<details class='gap-src'><summary>", 1)[1])
        file = views.data.phone(g.series.source_id).file_name
        rows = [r.locator.rpartition("!")[2] for r in (g.before, g.after)]
        start = f"{file}, rows {rows[0]} and {rows[1]}: {exact[0]}"
        assert source.startswith(start) and f" to {exact[1]} {b.tzname()} " in source[:120]
        # the report prints the same stretch, with the same length
        assert f": {e(length)}.</div>" in report.gap_card(g, views.data)


def test_the_page_and_the_report_count_the_same_stretches(app) -> None:
    conn = connect(app._open().db)
    try:
        printed = report.report_section(conn, Settings()).split("<h2>Quiet stretches</h2>", 1)[1]
    finally:
        conn.close()
    page = _get(app)
    listed = page.split("<section class='gap-list'>", 1)[1].split("</section>", 1)[0]
    assert printed.count("<div class='gap'>") == listed.count("<details class='gap-row'>") == 8
    assert "33 more stretches inside single threads are listed on the review screen" in printed
    assert "<summary>33 gaps inside single conversations</summary>" in page
    assert "The report prints the gaps above as quiet stretches" in _fold(page, "For the record")


ITEM1_WHATSAPP_ONLY = (
    "DELETE FROM messages WHERE source_id = 'item2'",
    "DELETE FROM calls WHERE source_id = 'item2'",
    "DELETE FROM messages WHERE thread_id IN (SELECT id FROM threads WHERE app <> 'WhatsApp')",
)
NO_CLAIMS_OR_DATES = (
    "DELETE FROM claims",
    "UPDATE govdoc_paragraphs SET text = replace(replace(text, 'March', 'July'), '2026', '2024')",
)


def _hole(source: str, start: str, end: str) -> tuple[str, ...]:
    where = f"source_id = '{source}' AND ts_utc > '{start}' AND ts_utc < '{end}'"
    return tuple(f"DELETE FROM {table} WHERE {where}" for table in ("messages", "calls"))


@pytest.mark.parametrize(
    ("statements", "finding"),
    [
        (
            ITEM1_WHATSAPP_ONLY,
            "1 stretch of 3 days or more has no messages in one app. It is on a date the "
            "document names.",
        ),
        (
            ITEM1_WHATSAPP_ONLY + NO_CLAIMS_OR_DATES,
            "1 stretch of 3 days or more has no messages in one app. It is not on a date the "
            "document names.",
        ),
        (
            NO_CLAIMS_OR_DATES,
            "8 stretches of 3 days or more have no messages in one app. None is on a date the "
            "document names.",
        ),
        (
            ("DELETE FROM claims", "DELETE FROM govdoc_paragraphs", "DELETE FROM govdocs"),
            "8 stretches of 3 days or more have no messages in one app.",
        ),
        (
            _hole("item1", "2026-03-10", "2026-03-20"),
            "11 stretches of 3 days or more have no records: 10 in one app and 1 on a whole "
            "phone. 8 are on dates the document names.",
        ),
        (
            ("UPDATE messages SET ts_utc = NULL", "UPDATE calls SET ts_utc = NULL"),
            "No gap can be worked out: no message or call in the phone files has a usable time.",
        ),
        (
            ("DELETE FROM messages", "DELETE FROM calls"),
            "No gap can be worked out: no message or call is in the phone files.",
        ),
    ],
    ids=["one", "one-elsewhere", "none-named", "no-document", "phone", "no-times", "no-records"],
)
def test_the_finding_in_each_state_and_the_limits_beside_it(changed, statements, finding) -> None:
    page = _get(changed(*statements))
    assert _said(page) == finding
    shown = _in_view(page)
    assert shown.count(report.NOT_FOUND) == 1  # beside the finding, in every state
    assert "so a gap may only be what their makers left out." in shown
    named = "On dates the document names" in shown  # one kind of gap on its own has no heading
    assert named == (" are on dates" in finding)


def test_with_no_gap_listed_the_page_says_that_is_not_completeness(changed) -> None:
    app = changed(expert="Pat Examiner")
    _save(app, gap_hours="2160")
    page = _get(app)
    assert _said(page) == "No gap of 90 days or more is listed."
    assert (
        "That does not mean the files are complete. The longest is 5 days 18 h: Telegram on "
        "Samsung Galaxy S22, February 18 to 24." in _in_view(page)
    )
    assert "<section class='gap-list" not in page and "inside single conversations" not in (
        _in_view(page)
    )


def test_a_call_log_that_goes_quiet_is_a_gap_in_calls(changed) -> None:
    """The demo has too few calls for one to be listed, so its log is filled at an even pace."""
    quiet = "source_id = 'item1' AND ts_utc > '2026-03-10T20' AND ts_utc < '2026-03-15'"
    app = changed(f"DELETE FROM calls WHERE {quiet}")
    times = [datetime(2026, 2, 17, 18, tzinfo=UTC) + timedelta(hours=3 * i) for i in range(300)]
    _add(
        app,
        "calls",
        "source_id = 'item1'",
        *(
            {
                "id": f"call:item1:Call Log!{900 + i}",
                "locator": f"Call Log!{900 + i}",
                "ts_utc": f"{at:%Y-%m-%dT%H:%M:%SZ}",
            }
            for i, at in enumerate(times)
            if not date(2026, 3, 11) <= at.date() < date(2026, 3, 15)
        ),
    )
    page = _get(app)
    assert _said(page) == (
        "9 stretches of 3 days or more have no records: 8 in one app and 1 in a call log. 6 are "
        "on dates the document names."
    )
    (g,) = [g for g in _gaps(app) if g.series.app == "Calls"]
    assert _line(page, g) == "Calls, Apple iPhone 13 March 10 to 14 4 days 3 h"
    row = _words(_opened(page, g))
    assert row.count("ing call from") == 2  # the call on either side, as its record says it
    assert (
        "The report item1.xlsx from Apple iPhone 13 (A2482) holds no calls between March 10" in row
    )
    assert "Read the conversation" not in row  # a call has none


# ---------------------------------------------------------------- an opened gap


def test_an_opened_gap_says_what_a_reader_needs_to_judge_it(app, views) -> None:
    """The accepted picture's gap: the records on either side with who sent them, what else the
    phone holds in that time, the claims about those dates and the way to the conversation."""
    page = _get(app)
    (g,) = [g for g in _wide(views) if (g.series.source_id, g.series.app) == ("item1", "WhatsApp")]
    row = _opened(page, g)
    assert _words(row).startswith(
        "Record Time From Message Last before March 19, 10:48 PM Marc Garage night First after "
        "March 24, 9:12 AM This phone morning. u at the shop? In the same days this phone's file "
        "holds 33 SMS, 30 Telegram messages and 1 call. Claims about these dates: C12, C14, "
        "C15, D01 Read the conversation Words that ask about this gap"
    )
    for cid in ("C12", "C14", "C15", "D01"):
        assert f"<a href='/claim?id={cid}'>{cid}</a>" in row
    assert "<a href='/selection/context?id=msg%3Aitem1%3AChats%21965'>Read the conversation" in row
    # the two phones hold the same two messages around it: a row each, and each says so
    assert "Samsung Galaxy S22 has the same gap, between the same two messages." in _words(row)
    (other,) = [
        g for g in _wide(views) if (g.series.source_id, g.series.app) == ("item2", "WhatsApp")
    ]
    same = "Apple iPhone 13 has the same gap, between the same two messages."
    assert same in _words(_opened(page, other))
    assert page.count("has the same gap, between the same two messages.") == 2


def test_a_copy_whose_record_writes_two_texts_still_makes_the_gap_the_same(changed) -> None:
    """The other phone's copy of the last message before the gap also writes other words."""
    app = changed(
        f"UPDATE messages SET body = body || '{TEXTS_APART}other words'"
        " WHERE id = 'msg:item2:Chats!847' AND body = 'night'"
    )
    (g,) = [
        g
        for g in _gaps(app)
        if (g.series.source_id, g.series.app, g.series.scope) == ("item1", "WhatsApp", "app")
    ]
    row = _words(_opened(_get(app), g))
    assert "Samsung Galaxy S22 has the same gap, between the same two messages." in row


def test_two_peoples_equal_words_do_not_make_two_phones_gaps_the_same(changed) -> None:
    """The other phone's "night", as its user sent it to somebody else, is no copy of the one this
    phone received (bug hunt find I39)."""
    chat, other = "thr:item2:WhatsApp:8", "acct:item2:WhatsApp:12125550188@s.whatsapp.net"
    app = changed(
        f"UPDATE message_recipients SET account_id = '{other}' WHERE message_id IN"
        f" (SELECT id FROM messages WHERE thread_id = '{chat}' AND direction = 'outgoing')",
        f"UPDATE messages SET sender_account_id = '{other}'"
        f" WHERE thread_id = '{chat}' AND direction = 'incoming'",
    )
    assert len([g for g in _gaps(app) if (g.series.scope, g.series.app) == ("app", "WhatsApp")]) > 1
    assert "has the same gap" not in _get(app)


def test_what_the_phone_holds_in_the_same_days_is_counted_from_its_records(app, views) -> None:
    page = _get(app)
    data = views.data
    for g in views.gaps:
        within = [
            r
            for r in data.records
            if r.source_id == g.series.source_id and r.ts_utc and g.start < r.ts_utc < g.end
        ]
        row = _words(_opened(page, g))
        said = row.split("In the same days this phone's file holds ", 1)[1].split(".", 1)[0]
        assert sum(int(n.replace(",", "")) for n in re.findall(r"[\d,]*\d", said)) == len(within)
        for name in {r.app for r in within if r.kind == "message"}:
            n = sum(r.app == name and r.kind == "message" for r in within)
            other = " other" if (g.series.scope, g.series.app) == ("thread", name) else ""
            assert f"{n}{other} {name}" in said


def test_a_gap_keeps_every_value_the_report_gives_one_step_away(app, views) -> None:
    """The exact times (the phone's, UTC and as printed), the place, the record ids, the pace,
    what was searched with the file's coverage, the other phones and the document's dates."""
    page = _get(app)
    shown = _in_view(page)
    assert "msg:item" not in shown and "a day" not in shown  # ids and paces wait in the folds
    for g in views.gaps:
        values = _opened(page, g).split("<details class='gap-src'>", 1)[1]
        for r in (g.before, g.after):
            assert r.ts_utc is not None
            assert timeline_rows.clock(r) in values
            assert f"<td>{r.ts_utc:%Y-%m-%d %H:%M:%S}</td>" in values
            assert f"<td>{q(r.ts_raw)}</td>" in values
            assert f"Excel row {r.locator.rsplit('!', 1)[-1]}</a></td>" in values
            assert f"<span class='mono'>{e(r.id)}</span>" in values
        told = _words(values)
        # the report's own numbers for the same stretch (its card and its facts)
        card = _words(report.gap_card(g, views.data))
        assert f"{g.per_day:.1f} a day between" in told and f"{g.per_day:.1f} a day between" in card
        assert f"about {g.expected:.0f} would fall in a stretch this long" in told
        assert f"about {g.expected:.0f} would fall in this stretch at that pace" in card
        assert told.count("That is a rate, not a count of missing records.") == 1
        assert "a curated report, which holds only the records its maker chose." in told
        for _, n in g.elsewhere:
            assert f"holds {n} message" in told and f"holds {n} record" in card
        given: dict[str, str] = {}  # a paragraph that gives one date twice is linked once
        for st in g.stated:
            place = f"'>{e(st.location)}</a>: {q(st.text)}"
            first = given.setdefault(place, st.id)
            assert f"<a href='/timeline#{e(first)}{place}" in values
        # the tier: two records read from the file, and a gap worked out between them
        assert "(observed)" in told and "(derived)" in told


def test_the_usual_pace_is_the_same_number_wherever_the_page_gives_it(app, views) -> None:
    """The record's line for each phone gives each app the pace its gaps are listed by."""
    rules = _words(_fold(_get(app), "For the record"))
    paces = {
        phone: dict(re.findall(r"(\w+) ([\d.]+)", line))
        for phone, line in re.findall(
            r"(Apple iPhone 13|Samsung Galaxy S22), a day: (.*?)\. ", rules
        )
    }
    for sp in views.strips:
        phone = gaps_rows._phone_names(views.data)[sp.source_id]
        assert len(paces[phone]) == len(sp.rows) == 5
        for (name, _), pace in zip(sp.rows, sp.pace, strict=True):
            assert paces[phone]["calls" if name == "Calls" else name] == f"{pace:.1f}"
        for g in _wide(views):
            if g.series.source_id == sp.source_id:
                assert paces[phone][str(g.series.app)] == f"{g.per_day:.1f}"
    assert "The pace is an average between the first and the last record, not a count" in rules


# ---------------------------------------------------------------- dates the document names


def test_a_gap_is_on_a_named_date_by_a_claims_dates_or_the_documents(app, views) -> None:
    listed = _get(app).split("<section class='gap-list'>", 1)[1].split("</section>", 1)[0]
    named, other = listed.split("<h2>On other dates</h2>", 1)
    assert named.count("<details class='gap-row'>") == 5
    for g in _wide(views):
        # to a week: "from March 10 through March 31" is about more than any one gap's days
        close = [st for st in g.stated if st.end and st.end - st.start <= timedelta(days=7)]
        rows = named if gaps_rows.gap_id(g) in named else other
        linked = "Claims about these dates" in _words(_opened(rows + "</section>", g))
        assert (rows is named) == (bool(close) or linked)


def test_a_claim_is_linked_by_the_dates_in_its_own_words_and_never_by_a_guess(changed) -> None:
    def linked(text: str, *more: str) -> bool:
        new = text.replace("'", "''")
        app = changed(f"UPDATE claims SET text = '{new}' WHERE id = 'C12'", *more)
        page = _get(app)
        g = next(
            g for g in _gaps(app) if (g.series.source_id, g.series.app) == ("item1", "WhatsApp")
        )
        return "/claim?id=C12'" in _opened(page, g)

    assert linked("Petrov wrote to Garage on March 21, 2026.")
    assert linked("Petrov wrote to Garage on March 21.")  # its document gives one year: 2026
    # days that do not follow each other are not compared on the Timeline, but each is named
    assert linked("Petrov wrote to Garage on March 21 and 28, 2026.")
    assert not linked("Petrov wrote to Garage on March 28, 2026.")  # another day
    assert not linked("Petrov wrote to Garage on March 21, 2025.")  # another year
    assert not linked("Petrov wrote to Garage from March 10 through March 31, 2026.")
    assert not linked("Petrov wrote to Garage on 3/5/2026 and 4/3/2026.")  # month or day first
    assert not linked("Petrov wrote to Garage.")
    # with two years, or none, in the document a date with no year is not read
    two = "UPDATE govdoc_paragraphs SET text = text || ' (2024 and 2025)'"
    none = "UPDATE govdoc_paragraphs SET text = replace(text, '2026', '')"
    assert not linked("Petrov wrote to Garage on March 21.", two)
    assert not linked("Petrov wrote to Garage on March 21.", none)


def test_a_date_that_could_not_be_read_is_said_and_matched_to_nothing(changed) -> None:
    app = changed(
        "UPDATE govdoc_paragraphs SET text = text || ' On 3/5/2026 they met. At 9 p.m. he left.'"
        " WHERE para_no = 4"
    )
    page = _get(app)
    assert (
        "1 date in the document could not be read to one day, so it is matched to no gap: see it "
        "on the Timeline." in _in_view(page)
    )  # the time of day with no date is not a date, so it is not counted
    at = re.search(r"<a href='/timeline#([^']+)'>see it on the Timeline</a>", page)
    assert at and f"id='{at[1]}'>" in _get(app, "/timeline")


# ---------------------------------------------------------------- the limits in view


@pytest.mark.parametrize(
    ("statements", "limit", "searched"),
    [
        ((), CURATED, "both curated reports in untested export formats, which hold only the"),
        (
            ("UPDATE sources SET fidelity = 'full_extraction'",),
            "Both phone files are full extractions: they hold what the tool could read from the "
            "phones, which may not be all the phones ever held. Every day",
            "both full extractions in untested export formats, which hold what the tool could",
        ),
        (
            ("UPDATE sources SET fidelity = 'unknown'",),
            "Neither phone file says whether it holds the full extraction, so a gap may only be "
            "what a file leaves out. The full extractions would show it: open the request letter.",
            "both files in untested export formats that do not say whether they hold the full",
        ),
        (
            ("UPDATE sources SET fidelity = 'full_extraction' WHERE id = 'item2'",),
            "item1.xlsx is a curated report, so a gap in it may only be what its maker left out. "
            "item2.xlsx is a full extraction: it holds what the tool could read from the phone, "
            "which may not be all the phone ever held. The full extraction would show it: open",
            "item2.xlsx from Samsung Galaxy S22 (SM-S901U), a full extraction in an untested",
        ),
    ],
    ids=["curated", "full", "unknown", "mixed"],
)
def test_what_the_files_cover_is_in_view_and_again_with_each_gap(
    changed, statements, limit, searched
) -> None:
    app = changed(*statements)
    page = _get(app)
    assert limit in _in_view(page) and searched in _words(_fold(page, "For the record"))
    # the letter that asks for the full extraction is offered while a file is not one
    assert ("'/request-letter'>open the request letter</a>" in page) == ("open" in limit)
    for g in _gaps(app):
        file = {"item1": "item1.xlsx", "item2": "item2.xlsx"}[g.series.source_id]
        row = _words(_opened(page, g))
        assert re.search(
            rf"Searched [^.]*? in {file}, a (curated report|full extraction|file that)", row
        )


def test_records_with_no_usable_time_are_a_limit_in_view(changed) -> None:
    sms = "SELECT m.id FROM messages m JOIN threads t ON t.id = m.thread_id WHERE t.app = 'SMS'"
    app = changed(
        f"UPDATE messages SET ts_utc = NULL WHERE id IN ({sms} AND m.source_id = 'item1' LIMIT 12)",
        f"UPDATE messages SET ts_utc = NULL WHERE id IN ({sms} AND m.source_id = 'item2' LIMIT 1)",
    )
    page = _get(app)
    shown = _in_view(page)
    assert "12 SMS in item1.xlsx have no usable time and could fall in a gap." in shown
    assert "item2.xlsx has no usable time" not in shown  # no SMS gap is listed on that phone
    for g in _gaps(app):
        n, row = g.series.untimed, _words(_opened(page, g))
        assert ("no usable time and could fall in this gap" in row) == bool(n)
        if g.series.scope == "app" and n:
            assert n == 12 and "12 records in this app have no usable time" in row
            assert " messages with a usable time between " in row or " SMS with a usable" in row
    rules = _words(_fold(page, "For the record"))
    assert "13 records have no usable time and are in no gap, pace or chart." in rules


@pytest.mark.parametrize(
    ("statement", "limit", "finding"),
    [
        (
            "UPDATE devices SET timezone = NULL WHERE id = 'dev:item2'",
            "item2.xlsx does not state the phone's time zone, so its times are in UTC and its "
            "gaps are not matched to dates in the document. You can give the time zone on Set up "
            "and run.",
            "3 are on dates the document names. 4 could not be matched.",
        ),
        (
            "UPDATE devices SET timezone = NULL",
            "item1.xlsx and item2.xlsx do not state the phone's time zone, so their times are in "
            "UTC and their gaps are not matched to dates in the document. You can give the time "
            "zones on Set up and run.",
            "They could not be matched to dates the document names.",
        ),
        (
            "UPDATE devices SET timezone = '(UTC+99:00) Mars' WHERE id = 'dev:item1'",
            "item1.xlsx gives a time zone Mabillon cannot read ((UTC+99:00) Mars), so its times "
            "are in UTC and its gaps are not matched to dates in the document.",
            "2 are on dates the document names. 4 could not be matched.",
        ),
    ],
    ids=["one", "both", "unread"],
)
def test_a_phone_with_no_time_zone_is_never_matched_to_a_day(
    changed, statement, limit, finding
) -> None:
    app = changed(statement)
    page = _get(app)
    assert limit in _in_view(page) and _said(page).endswith(finding)
    data = {g.series.source_id for g in _gaps(app)}
    assert data == {"item1", "item2"}
    listed = page.split("<section class='gap-list'>", 1)[1].split("</section>", 1)[0]
    unmatched = listed if "They could" in finding else listed.split("<h2>Not matched to", 1)[1]
    assert "Claims about these dates" not in unmatched and "/timeline#" not in unmatched
    assert "UTC</td>" in unmatched  # and each time says so


# ---------------------------------------------------------------- the folds at the end


def _charted(page: str) -> dict[str, tuple[list[tuple[str, int]], list[str]]]:
    """Each drawing by the names it points at: its counts by day, and its shaded stretches."""
    out = {}
    names = {i: _words(w) for i, w in re.findall(r"id='(chart-[\d-]+)'>(.*?)</(?:span|p)>", page)}
    for ids, body in re.findall(
        r"<svg class='gap-days'[^>]*aria-labelledby='([^']+)'>(.*?)</svg>", page
    ):
        counts = re.findall(r"<rect x='\d+' width='12' height='36'><title>([^:]+): ([\d,]+)", body)
        shades = re.findall(r"<rect class='gap-shade'[^>]*><title>([^<]+)</title>", body)
        name = ", ".join(names[i] for i in ids.split())
        out[name] = ([(day, int(n.replace(",", ""))) for day, n in counts], shades)
    return out


def test_the_chart_draws_the_reports_counts_and_shades_the_listed_gaps(app, views) -> None:
    page = _get(app)
    fold = _fold(page, "Every day on a chart")
    assert "Messages and calls a day. A shaded stretch is a gap from the list." in _words(fold)
    drawn = _charted(fold)
    phones = {"item1": "Apple iPhone 13", "item2": "Samsung Galaxy S22"}
    assert len(drawn) == sum(len(sp.rows) for sp in views.strips) == 10
    for sp in views.strips:
        for name, counts in sp.rows:
            days = [(f"{d:%B} {d.day}", n) for d, n in zip(sp.labels, counts, strict=True) if n]
            bars, shades = drawn[f"{name}, {phones[sp.source_id]}"]
            assert bars == days
            mine = [
                g
                for g in _wide(views)
                if (g.series.source_id, g.series.app) == (sp.source_id, name)
            ]
            assert sorted(shades) == sorted(
                _line(page, g)
                .split(f"{phones[sp.source_id]} ", 1)[1]
                .replace(" days", " days")
                .replace(f" {report.fmt_delta(g.seconds)}", f", {report.fmt_delta(g.seconds)}")
                for g in mine
            )
    # the drawing takes its places and heights from attributes, its colors from the stylesheet
    assert "style=" not in fold and "fill=" not in fold


IN_TWO_YEARS = "UPDATE messages SET ts_utc = '2025' || substr(ts_utc, 5) WHERE ts_utc < '2026-03'"


@pytest.mark.parametrize(
    "statements",
    [
        (),  # days, over a change of the clock
        (IN_TWO_YEARS,),  # weeks
        ("UPDATE devices SET timezone = NULL WHERE id = 'dev:item1'",),  # UTC days
        ("DELETE FROM messages WHERE source_id = 'item1'", "DELETE FROM calls"),  # one phone
        ("UPDATE messages SET ts_utc = NULL", "UPDATE calls SET ts_utc = NULL"),  # none
    ],
    ids=["days", "weeks", "no-zone", "one-phone", "no-times"],
)
def test_the_chart_counts_each_day_as_the_shared_strips_do(changed, statements) -> None:
    """The page counts between the midnights, which a large case needs; core/timeline/gaps.py
    strips finds every record's local day. The days, the counts and the paces are the same."""
    conn = connect(changed(*statements)._open().db)
    try:
        data = CaseRecords(conn)
        mine = gaps_chart.by_day(data, gaps_rows.read(conn, data, []).times)
    finally:
        conn.close()
    assert mine == strips(data)
    assert [sp.unit for sp in mine] == {IN_TWO_YEARS: ["week", "week"]}.get(
        "".join(statements), ["day"] * len(mine)
    )


def test_a_shade_runs_from_the_minute_a_gap_starts_to_the_minute_it_ends(app, views) -> None:
    fold = _fold(_get(app), "Every day on a chart")
    (g,) = [g for g in _wide(views) if (g.series.source_id, g.series.app) == ("item1", "WhatsApp")]
    x, width = map(float, re.search(r"gap-shade' x='([\d.]+)' width='([\d.]+)'", fold).groups())  # type: ignore[union-attr]
    assert width == pytest.approx(12 * g.seconds / 86400, abs=0.1)
    first = next(sp.labels[0] for sp in views.strips if sp.source_id == "item1")
    a = g.before.local()
    assert a is not None
    assert x == pytest.approx(
        12 * ((a.date() - first).days + (a.hour * 60 + a.minute) / 1440), abs=0.1
    )


def _axis(first: date, days: int, unit: str = "day") -> list[tuple[float, str]]:
    step = 1 if unit == "day" else 7
    labels = tuple(first + timedelta(days=i) for i in range(0, days, step))
    drawn = gaps_chart._axis(Strip("s", unit, labels, (), None))
    return [(float(x), w) for x, w in re.findall(r"<text x='([\d.]+)%'[^>]*>([^<]+)<", drawn)]


@pytest.mark.parametrize(
    ("first", "days", "unit", "names"),
    [
        (date(2026, 2, 16), 48, "day", ["February 16", "March 1", "March 15", "April 1"]),
        (date(2026, 3, 1), 1, "day", ["March 1"]),
        (date(2025, 12, 20), 40, "day", ["December 20, 2025", "January 15, 2026"]),
        (date(2026, 1, 3), 110, "day", ["January", "February", "March", "April"]),
        (date(2025, 2, 3), 420, "week", ["February 2025", "July 2025", "December 2025"]),
        (date(2024, 3, 4), 826, "week", ["March 2024", "2025", "2026"]),
        (date(2016, 5, 2), 3640, "week", ["May 2016", "2020", "2022", "2024", "2026"]),
    ],
)
def test_the_charts_dates_fit_a_phone_however_long_the_records_run(
    first, days, unit, names
) -> None:
    found = _axis(first, days, unit)
    assert [w for _, w in found] == names
    places = [x for x, _ in found]
    assert places == sorted(places) and all(0 <= x <= 101 for x in places)


def test_a_chart_by_week_says_so(changed) -> None:
    app = changed(*ITEM1_WHATSAPP_ONLY, IN_TWO_YEARS)
    page = _get(app)
    fold = _fold(page, "Every week on a chart")
    assert "Messages and calls a week." in _words(fold)
    ((bars, shades),) = [x for name, x in _charted(fold).items() if name.startswith("WhatsApp")]
    assert all(re.fullmatch(r"Week of \w+ \d+, 202[56]", when) for when, _ in bars)
    conn = connect(app._open().db)
    try:
        timed = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE source_id = 'item1' AND ts_utc IS NOT NULL"
        ).fetchone()[0]
    finally:
        conn.close()
    assert sum(n for _, n in bars) == timed > 0  # the phone holds WhatsApp only
    # with two years in the records, every date on the page carries its year
    assert any(re.match(r"February 28, 2025 to March \d, 2026, ", x) for x in shades)
    assert "Every date is in" not in _words(_fold(page, "For the record"))


def test_the_gaps_inside_conversations_are_counted_and_the_longest_come_first(app, views) -> None:
    fold = _fold(_get(app), "33 gaps inside single conversations")
    said = _words(fold)
    assert said.startswith(
        "The app has other messages in these days, but this conversation has none. The six "
        "longest: Bay Ridge Tire SMS, Samsung Galaxy S22 March 15 to 29 14 days 11 h"
    )
    first, rest = fold.split("<details class='gap-more'><summary>Show the other 27", 1)
    assert first.count("<details class='gap-row'>") == 6
    assert rest.split("<summary>Shortest gap", 1)[0].count("<details class='gap-row'>") == 27
    threads = sorted((g.seconds for g in views.gaps if g.series.scope == "thread"), reverse=True)
    ids = re.findall(r"id='(gap-\w+)'", fold)
    by_id = {gaps_rows.gap_id(g): g.seconds for g in views.gaps}
    assert [by_id[i] for i in ids if i in by_id][:33] == threads


def test_a_conversation_whose_app_is_quiet_too_is_not_said_to_be_alone(changed) -> None:
    """An app's own pace can be too slow for its gap to be listed. Then the app holds nothing
    else in the conversation's days either, and the page does not say that it does."""
    app = changed()
    telegram = "source_id = 'item1' AND app = 'Telegram'"
    _add(app, "threads", telegram, {"id": "thr:item1:Telegram:99", "title": "An old one"})
    old = {
        "id": "msg:item1:Chats!90001",
        "locator": "Chats!90001",
        "thread_id": "thr:item1:Telegram:99",
        "ts_utc": "2025-01-01T12:00:00Z",
    }
    _add(app, "messages", f"thread_id IN (SELECT id FROM threads WHERE {telegram})", old)
    page = _get(app)
    fold = _words(_fold(page, "34 gaps inside single conversations"))
    assert fold.startswith(
        "This conversation has no messages in these days; the app has others, except in 1 of "
        "these gaps. The six longest:"
    )
    (g,) = [
        g
        for g in _gaps(app)
        if g.series.scope == "thread" and "no other Telegram message" in _words(_opened(page, g))
    ]
    assert g.series.source_id == "item1" and g.series.app == "Telegram"
    assert "holds 27 WhatsApp messages, 24 SMS, 2 calls and no other Telegram message." in (
        _words(_opened(page, g))
    )


def test_a_long_list_folds_after_twenty_and_never_folds_one_row(app, views) -> None:
    conn = connect(app._open().db)
    try:
        v = gaps_rows.read(conn, views.data, views.gaps)
        lists = {n: gaps_page._rows(list(v.gaps[:n]), v, gaps_page.SHOWN) for n in (20, 21, 22, 41)}
    finally:
        conn.close()
    for n, more in ((20, 0), (21, 0), (22, 2), (41, 21)):
        in_view, *folded = lists[n].split("<details class='gap-more'><summary>")
        assert in_view.count("<details class='gap-row'>") == n - more
        assert [x.count("<details class='gap-row'>") for x in folded] == ([more] if more else [])
        assert all(x.startswith(f"Show the other {more}") for x in folded)


def test_a_link_to_a_gap_lands_inside_its_row_whatever_length_is_listed(app, views) -> None:
    """A browser opens a closed row when the link names something inside it, so the id is there;
    it is made of the two records around the gap, so another length keeps it."""
    page = _get(app)
    for g in views.gaps:
        gid = gaps_rows.gap_id(g)
        assert re.fullmatch(r"gap-[0-9a-f]{12}", gid)
        assert page.count(f"</summary><div class='in' id='{gid}'>") == 1
    shorter = {gaps_rows.gap_id(g) for g in _gaps(app, Settings(gap_hours=48))}
    kept = [g for g in views.gaps if gaps_rows.gap_id(g) in shorter]
    assert len(kept) == len(views.gaps)


# ---------------------------------------------------------------- the shortest gap to list


def _changes(app: App) -> list[tuple[str, dict]]:
    """Every change of the two numbers in the audit log: who made it, and from what to what."""
    conn = connect(app._open().db)
    try:
        rows = conn.execute(
            "SELECT actor, payload_json FROM audit_log WHERE action = 'timeline.settings'"
            " ORDER BY seq"
        ).fetchall()
    finally:
        conn.close()
    return [(actor, json.loads(payload)) for actor, payload in rows]


def test_the_length_is_set_here_and_the_tolerance_stays_as_it_is(changed) -> None:
    app = changed(expert="Pat Examiner")
    page = _get(app)
    fold = _fold(page, "Shortest gap to list: 3 days")
    assert "<label for='gap-hours'>List gaps of at least</label>" in fold
    assert "id='gap-hours' name='gap_hours'" in fold and "value='72'" in fold
    assert "tolerance" not in _words(fold)  # that one belongs to the Timeline
    assert "Saving is written to the audit log with your name. It changes no verdict." in _words(
        fold
    )

    assert _save(app, gap_hours="48") == "/gaps"
    assert app.flash == (
        "Saved: gaps of 2 days or more are listed. The report uses the same number. No verdict "
        "changes.",
        False,
    )
    page = _get(app)
    assert "stretches of 2 days or more" in _said(page)
    assert "Shortest gap to list: 2 days" in _in_view(page)
    kept = json.loads((Path(app._open().db).parent / "case.json").read_text())
    assert kept["gap_min_hours"] == 48
    assert app._timeline() == Settings(gap_hours=48)  # the tolerance is the one it was
    by, what = "expert:Pat Examiner", {"tolerance_min": [5, 5], "gap_hours": [72, 48]}
    assert _changes(app) == [(by, what)]

    _save(app, gap_hours="48")
    assert app.flash == ("No change: gaps of 2 days or more are already listed.", False)
    assert _changes(app) == [(by, what)]  # and nothing is logged for it
    _save(app, gap_hours="100")
    assert app.flash[0].startswith("Saved: gaps of 100 hours or more are listed.")


@pytest.mark.parametrize("typed", ["three", "0", "9999", "2.5", "", "<b>72</b>"])
def test_a_refused_length_comes_back_as_typed_with_what_is_wrong(changed, typed) -> None:
    app = changed(expert="Pat Examiner")
    assert _save(app, gap_hours=typed) == "/gaps#shortest"
    assert app.flash == ("Not recorded: shortest stretch is whole hours from 1 to 2160", True)
    page = _get(app)
    assert "<details id='shortest' open>" in page
    assert f"value='{e(typed)}' aria-describedby='gap-unit gap-wrong' aria-invalid='true'>" in page
    assert "Use a whole number of hours from 1 to 2,160 (90 days)." in _in_view(page)
    assert "stretches of 3 days or more" in _said(page) and _changes(app) == []  # nothing saved
    again = _get(app)  # shown once
    assert "<details id='shortest'>" in again and "value='72'" in again


def test_a_refused_length_never_shows_in_another_case(changed) -> None:
    app = changed(expert="Pat Examiner")
    _save(app, gap_hours="three")
    case = app.case
    assert case is not None and app._gap_draft == (str(case.db), "three")
    app._gap_draft = ("another case's database", "three")
    page = _get(app).split("<div class='pl pg-gaps'>", 1)[1]
    assert "three" not in page and "<details id='shortest'>" in page and "value='72'" in page


def test_without_a_name_the_page_says_how_to_change_the_length(app) -> None:
    fold = _fold(_get(app), "Shortest gap to list: 3 days")
    assert "<form" not in fold and "name='gap_hours'" not in fold
    assert _words(fold).startswith(
        "Gaps of at least 72 hours are listed. To change it, enter your name first."
    )
    assert _save(app, gap_hours="48") == "/gaps#shortest"
    flash = app.flash
    app.flash, app._gap_draft = None, None
    assert flash and flash[1] and "enter your name" in flash[0]
    assert app._timeline().gap_hours == 72 and _changes(app) == []


def test_the_timelines_form_still_saves_both_numbers_in_its_own_words(changed) -> None:
    app = changed(expert="Pat Examiner")
    assert _save(app, tolerance_min="300", gap_hours="48", next="/timeline") == "/timeline"
    assert app.flash == (
        "Saved: time tolerance 300 min, shortest quiet stretch 48 h. Findings only; no verdict "
        "changes.",
        False,
    )
    assert _save(app, tolerance_min="300", gap_hours="x", next="/timeline") == "/timeline"
    assert app._gap_draft is None  # a refusal there is not carried to this page


# ---------------------------------------------------------------- words to copy, and safe text


@pytest.mark.parametrize(
    ("fidelity", "opens", "asks"),
    [
        (
            "curated_report",
            "The report item1.xlsx from Apple iPhone 13 (A2482) holds no WhatsApp messages "
            "between March 19, 2026, 10:48:05 PM and March 24, 2026, 9:12:44 AM "
            "(America/New_York). The defense asks whether the extraction it was made from holds "
            "WhatsApp messages for that time,",
            "which filters, date ranges, tags or categories were used to choose the report's",
        ),
        (
            "full_extraction",
            "The extraction item1.xlsx from Apple iPhone 13 (A2482) holds no WhatsApp messages",
            "whether the tool found data for that time that it could not read, and whether any "
            "record was left out of this file.",
        ),
        (
            "unknown",
            "The file item1.xlsx from Apple iPhone 13 (A2482) holds no WhatsApp messages",
            "whether this file holds everything in the extraction, and whether the extraction "
            "holds WhatsApp messages for that time.",
        ),
    ],
)
def test_the_words_that_ask_about_a_gap_are_text_to_copy(changed, fidelity, opens, asks) -> None:
    app = changed(f"UPDATE sources SET fidelity = '{fidelity}'")
    page = _get(app)
    g = next(g for g in _gaps(app) if (g.series.source_id, g.series.app) == ("item1", "WhatsApp"))
    draft = _opened(page, g).split("<details class='gap-ask'>", 1)[1].split("</details>", 1)[0]
    words = _words(draft.split("<p class='gap-words'>", 1)[1].split("</p>", 1)[0])
    assert words.startswith(opens) and asks in words
    assert "Mabillon sends nothing." in _words(draft)
    assert not re.search(r"<(form|button|input|textarea|a)\b", draft)


def test_every_fold_of_a_gap_has_a_name_of_its_own(app) -> None:
    """A screen reader lists a page's folds by their names, so no two read the same."""
    page = _get(app).split("<div class='pl pg-gaps'>", 1)[1]
    names = [_words(x) for x in re.findall(r"<summary>(.*?)</summary>", page, flags=re.S)]
    assert len(names) == 3 * 41 + 5
    assert len(set(names)) == len(names)


HOSTILE = 'Leader</td></table><script>alert(1)</script> "deleted" & <b>guilty</b>'


def test_source_names_show_as_text_whatever_they_hold(changed) -> None:
    """A phone, a file, an app, a person, a conversation or a message can hold markup or a word
    the tool never says: each shows as cited text, and the page is still drawn."""
    app = changed(
        f"UPDATE devices SET label = '{HOSTILE} (SM-1)' WHERE id = 'dev:item1'",
        f"UPDATE sources SET file_name = '{HOSTILE}.xlsx' WHERE id = 'item1'",
        f"UPDATE threads SET title = '{HOSTILE}'",
        f"UPDATE threads SET app = '{HOSTILE}' WHERE app = 'Telegram'",
        f"UPDATE accounts SET identifier = identifier || '{HOSTILE}', display_name = '{HOSTILE}'",
        f"UPDATE messages SET body = '{HOSTILE}'",
    )
    page = _get(app)
    body = page.split("<div class='pl pg-gaps'>", 1)[1]
    assert "<script" not in body and "<b>" not in body and "<td></table>" not in body
    assert _words(q(HOSTILE)) in _words(body)
    # nothing of a source stands in an attribute, where the word check could not tell it apart
    for value in re.findall(r"=(?:'([^']*)'|\"([^\"]*)\")", body):
        assert not re.search("leader|deleted|guilty", "".join(value), re.I), value


def test_names_the_file_does_not_give_are_said_to_be_missing(changed) -> None:
    app = changed(
        "UPDATE threads SET title = NULL",
        "UPDATE messages SET body = '', sender_account_id = NULL, direction = 'unknown'",
        "UPDATE devices SET label = '' WHERE id = 'dev:item1'",
        "UPDATE devices SET label = 'Phone (A1)' WHERE id = 'dev:item2'",
    )
    page = _get(app)
    assert "WhatsApp, item1.xlsx March 19 to 24" in _in_view(page)  # the file stands for it
    assert "WhatsApp, Phone March 19 to 24" in _in_view(page)  # without its model number
    row = _words(_opened(page, next(g for g in _gaps(app) if g.series.scope == "app")))
    assert "Sender not known (no text)" in row


def test_two_phones_of_one_name_are_told_apart_by_their_files(changed) -> None:
    shown = _in_view(_get(changed("UPDATE devices SET label = 'Apple iPhone 13 (A2482)'")))
    assert "WhatsApp, Apple iPhone 13, item1.xlsx March 19" in shown
    assert "WhatsApp, Apple iPhone 13, item2.xlsx March 19" in shown


# ---------------------------------------------------------------- every other state


def test_with_no_phone_file_the_page_has_the_one_thing_to_do(changed) -> None:
    app = changed(
        "PRAGMA foreign_keys = OFF",
        *(f"DELETE FROM {t}" for t in ("messages", "calls", "threads", "accounts", "devices")),
        "DELETE FROM sources WHERE kind <> 'govdoc'",
    )
    page = _get(app)
    assert _said(page) == "There is no phone file to look for gaps in yet."
    assert "Add the phone files and the gaps show at once. No audit is needed first." in (
        _in_view(page)
    )
    assert "<a class='button primary' href='/setup?open=files#files'>Add the files</a>" in page
    assert "<details" not in page.split("<div class='pl pg-gaps'>", 1)[1]


def test_a_running_audit_leaves_the_page_and_its_form_as_they_are(changed) -> None:
    app = changed(expert="Pat Examiner")
    cut = "<div class='pl pg-gaps'>"
    before = _get(app).split(cut, 1)[1]
    app.jobs.current = Job("audit", app._open().db, done=5, total=23)
    assert _get(app).split(cut, 1)[1] == before
    assert _save(app, gap_hours="48") == "/gaps" and app.flash and not app.flash[1]


def test_the_page_reads_each_kind_of_thing_once_however_many_gaps_it_lists(app) -> None:
    def queries(hours: int) -> tuple[int, int]:
        conn, asked = connect(app._open().db), []
        conn.set_trace_callback(asked.append)
        out = gaps_page.gaps_page(conn, app._page(), Settings(gap_hours=hours))
        conn.close()
        return out.count("<details class='gap-row'>"), len(asked)

    (few, a), (many, b) = queries(168), queries(24)
    assert few < 20 and many > 100
    assert a == b


def test_the_page_opens_no_record_and_sends_nothing(app) -> None:
    """A link to a record's own page is logged as a record the examiner was shown; the rows here
    link to conversations, which log themselves when they are opened."""
    page = _get(app).split("<div class='pl pg-gaps'>", 1)[1]
    assert "/evidence?id=" not in page and "http" not in page.replace("http-equiv", "")
    assert "<script" not in page and "style=" not in page
    ids = set(re.findall(r"/selection/context\?id=([^'&]+)", page))
    assert _get(app, "/timeline").count("<h1>Timeline</h1>") == 1
    r = app.handle(Request("GET", "/selection/context", {"id": "msg:item1:Chats!965"}, dict(HOST)))
    assert r.status == 200 and "msg%3Aitem1%3AChats%21965" in ids


def test_the_record_says_how_the_gaps_were_found_and_what_was_searched(app) -> None:
    said = _words(_fold(_get(app), "For the record"))
    for words in (
        "Each gap is worked out by code from the stored times of the records (derived). Times "
        "are the phones' local time, America/New_York. Every date is in 2026.",
        "A row number is the spreadsheet's own, not the report's # column.",
        f"A gap is listed when it is at least 72 hours long and at least {MIN_EXPECTED} records "
        "would fall in it at the usual pace of that app, conversation or phone.",
        "A gap is on a date the document names when a document or a claim gives a date, a time "
        "or a period of up to 7 days that touches it.",
        "Searched: item1.xlsx from Apple iPhone 13 (A2482) and item2.xlsx from Samsung Galaxy S22 "
        "(SM-S901U), both curated reports in untested export formats, which hold only the records "
        "their makers chose. Check results against the source tool.",
        "Time before an app's first record or after its last is not counted as a gap.",
        "No gap changes a verdict.",
    ):
        assert words in said

"""The page in front of the report (/report, ui/report_page.py): what still waits, what the report
says now, the limits it prints, and where to read and save it. The report itself is at
/report/read and in the saved file, exactly as core/report prints it.

Synthetic case01 only: the demo case, and a first case walked through the screen's own forms with
the scripted stand-ins of tests/test_start_case.py. No model."""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.audit import testability
from core.audit.invariants import InvariantViolation
from core.casework import cases
from core.contracts import ClaimStatus, EvidenceStatus
from core.db import connect
from core.report.html import Header, render_report
from core.report.timeline import compute
from core.review import actions, activity, audit_log
from core.review.redecide import redecide
from core.timeline.settings import Settings
from eval import demo
from tests.test_app_window import ask
from tests.test_start_case import (
    PORT,
    Supports,
    _add_gold_claims,
    _make_case,
    _stipulate,
    components_for,
    extractor_for,
    get,
    inputs,  # noqa: F401
    post,
    send_file,
    wait,
)
from ui import app as app_module
from ui import downloads, report_page, theme
from ui import standing as S
from ui.app import App
from ui.pages import GROUNDS
from ui.server import make_server

NAME = "Test Examiner"
EXPERT = f"expert:{NAME}"
AT = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
# every way to the report itself: on screen, and the two addresses of the file
READ, SAVE, FILE = ("/report/read", {}), ("/report", {"download": "1"}), ("/report.html", {})


@pytest.fixture(scope="module")
def demo_case(tmp_path_factory) -> Path:  # noqa: ANN001
    """The demo's folder: 23 claims audited, 3 wait on the examiner."""
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    return case.folder


@pytest.fixture
def app(demo_case: Path, tmp_path: Path) -> App:
    """A copy of it on the screen, for one test to change."""
    folder = Path(shutil.copytree(demo_case, tmp_path / "cases" / "demo"))
    a = App(home=tmp_path / "cases", port=PORT, expert=NAME, model_check=None)
    a.open_case(cases.Case(folder / "case.db"))
    return a


@pytest.fixture
def window(demo_case: Path, tmp_path: Path, monkeypatch) -> Iterator:  # noqa: ANN001
    """The same case in Mabillon's own window, which saves a download itself."""
    folder = tmp_path / "Downloads"
    monkeypatch.setattr(downloads, "downloads_folder", lambda home=None: folder)
    case = Path(shutil.copytree(demo_case, tmp_path / "cases" / "demo"))
    server = make_server(home=tmp_path / "cases", port=0, expert=NAME, download_folder=folder)
    server.app.open_case(cases.Case(case / "case.db"))
    yield server
    server.server_close()


def _ask(server, path: str) -> tuple[int, dict, str]:  # noqa: ANN001
    key, port = server.key, server.server_address[1]
    came_from = f"http://127.0.0.1:{port}/report"
    headers = {"Cookie": f"{key.cookie_name}={key.value}", "Referer": came_from}
    status, got, body = ask(server, path, headers)
    return status, got, body.decode("utf-8")


def _page(app: App) -> str:
    r = get(app, "/report")
    assert r.status == 200
    return r.text


def _said(page: str) -> str:
    """The words of the page's main column, folds included, as plain text."""
    main = page.split("<main", 1)[1].split(">", 1)[1].replace("</a><span>", "</a> <span>")
    words = re.sub(r"</?(?:a|b|bdi|span|strong)\b[^>]*>", "", main)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", words)).split())


def _solid(page: str) -> list[str]:
    main = page.split("<main", 1)[1]
    found = re.findall(r"class='(?:button )?primary'[^>]*>(.*?)</(?:a|button)>", main, re.S)
    return [re.sub(r"<[^>]+>", "", x) for x in found]


def _between(page: str, start: str, end: str) -> str:
    return page.split(start, 1)[1].split(end, 1)[0]


def _listed(page: str) -> list[str]:
    """The claims the steps name, by the address each one opens."""
    steps = _between(page, "<ol class='rep-steps'>", "</ol>")
    return re.findall(r"<li><a href='/claim\?id=([^'#]+)(?:#verdict)?'>", steps)


def _tally(page: str) -> dict[str, int]:
    rows = _between(page, "<ul class='rep-tally'>", "</ul>")
    found = re.findall(r"<li><b>(\d+)</b>.*?<span class='w'>(.*?)</span>", rows, re.S)
    return {html.unescape(words): int(n) for n, words in found}


def _summary(report: str) -> dict[str, int]:
    """The verdict counts the report prints."""
    table = _between(report, "<h2>Summary</h2>", "</table>")
    found = re.findall(r"<tr><td>(.*?)</td><td>(\d+)</td></tr>", table)
    return {html.unescape(words): int(n) for words, n in found}


def _views(app: App) -> list[tuple[str, dict]]:
    with closing(connect(app.case.db)) as conn:
        rows = conn.execute("SELECT payload_json FROM audit_log WHERE action = 'view' ORDER BY seq")
        return [(p["page"], p.get("query", {})) for (x,) in rows if (p := json.loads(x))]


def _change(app: App, do: Callable[[sqlite3.Connection], object]) -> None:
    with closing(connect(app.case.db)) as conn, conn:
        do(conn)


def _accept(app: App, claim: str) -> int:
    """Accept every open item of one claim on its own page; how many there were."""
    with closing(connect(app.case.db)) as conn:
        st = next(x for x in S.standing(conn).states if x.claim.id == claim)
        items = [x.id for x in S.open_items(st)]
    for item in items:
        post(app, "/evidence/decide", id=item, status="accepted", reason="Read it.")
    return len(items)


def _decide_all(conn: sqlite3.Connection) -> None:
    """Every record decided, the agent's proposal rejected, and the verdicts re-run."""
    st = S.standing(conn)
    for x in st.to_review:
        for item in S.open_items(x):
            actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
        if x.agent_waiting:
            p = testability.proposals(conn, st.run)[x.claim.id]
            actions.decide_repair(conn, x.claim.id, p.run_id, p.attempt, False, EXPERT, "No.")
    redecide(conn, EXPERT)
    actions.confirm_verdict(conn, "D03", EXPERT, "Checked by hand.")


def _confirm_all(conn: sqlite3.Connection) -> None:
    for x in S.standing(conn).to_confirm:
        actions.confirm_verdict(conn, x.claim.id, EXPERT, "Read it.")


# ---------------------------------------------------------------- the report stays what it is


def test_the_report_is_what_core_report_prints_on_screen_and_in_the_file(app):
    """The page took the report's old address. The report itself gains and loses nothing: the
    file is core/report's own bytes, and the screen adds only its fonts and its two links."""
    app.clock = lambda: AT

    def printed() -> str:
        header = Header(app.case.name, NAME, AT)
        with closing(connect(app.case.db)) as conn:
            return render_report(conn, timeline=app._timeline(), header=header)

    page = _page(app)
    assert "<h1>Report</h1>" in page and "Mabillon claims report" not in page
    assert "<a class='button' href='/report/read'>Read the report</a>" in page
    for path, query in (SAVE, FILE):
        want = printed()
        r = get(app, path, **query)
        assert r.body == want.encode("utf-8")
        assert (r.header("Content-Disposition") or "").startswith("attachment; ")
    want = printed()
    links = (
        "<p class='screen-only screen-back'><a href='/'>Back to the case</a> · "
        "<a href='/report?download=1'>Save this report (HTML)</a></p>"
    )
    r = get(app, "/report/read", download="1")  # the reading address never becomes a file
    assert r.header("Content-Disposition") is None and r.text.count(links) == 2
    added = f"{theme.FONT_CSS}{app_module.REPORT_SAID_CSS}"
    assert r.text.replace(links, "").replace(added, "", 1) == want


def test_only_a_report_that_is_made_anchors_the_log(app):
    """Opening the page makes no report, so it leaves the log's anchor alone. Each view is
    logged under its own address."""
    anchors = audit_log.anchors_path(app.case.db)
    before = anchors.read_bytes()
    _page(app)
    assert anchors.read_bytes() == before
    for path, query in (READ, SAVE, FILE):
        assert get(app, path, **query).status == 200
        assert anchors.read_bytes() != before
        before = anchors.read_bytes()
    assert _views(app)[-4:] == [("/report", {}), READ, SAVE, FILE]
    assert all(path in activity.PAGES for path, _query in _views(app))


@pytest.mark.parametrize("path, query", [READ, SAVE, FILE])
def test_a_report_whose_log_cannot_be_anchored_is_not_made(app, monkeypatch, path, query):
    def unwritable(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise audit_log.AnchorUnwritable(anchors, OSError("read-only"))

    anchors, before = audit_log.anchors_path(app.case.db), _views(app)
    case = app.case
    monkeypatch.setattr(audit_log, "anchor", unwritable)
    r = get(app, path, **query)
    assert (r.status, r.header("Location"), r.body) == (303, "/cases", b"")
    assert app.flash[0].startswith("No report: ") and app.case is None
    app.case = case
    assert _views(app) == before


@pytest.mark.parametrize("path, query", [READ, SAVE, FILE])
def test_a_refused_report_says_so_on_the_page_and_nothing_is_saved(app, monkeypatch, path, query):
    """core/report refuses a report whose own words hold one Mabillon never prints. The page it
    was asked from says so, cites what the check said, and offers no file."""
    why = "report says 'deleted': ...the <b>messages</b> were deleted before..."

    def refuse(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise InvariantViolation(why)

    before = _views(app)
    monkeypatch.setattr(app_module, "render_report", refuse)
    r = get(app, path, **query)
    assert r.status == 500 and r.header("Content-Disposition") is None and r.on_saved is None
    said = _said(r.text)
    assert "No report was made, and nothing was saved." in said
    assert f"Page withheld: {why}" in said and html.escape(why, quote=True) in r.text
    assert "<a href='/help#bug-report'>Send a bug report</a>" in r.text
    assert re.search(r"<a href='/report' class=on aria-current=page>", r.text)  # its tab
    assert "3 of 23 claims left" in said  # the rest of the page stands
    assert _views(app) == before


# ---------------------------------------------------------------- what still waits


def test_the_claims_that_wait_are_the_claims_pages_in_its_order(app):
    cards = re.findall(r"<li class='ncard[^']*' id='need-([^']+)'>", get(app, "/claims").text)
    page = _page(app)
    assert _listed(page) == cards == ["D03", "C05", "C16"]
    said = _said(page)
    assert "Not finished: 3 claims need you Review the next claim" in said
    assert "<a class='button primary' href='/claim?id=D03'>Review the next claim</a>" in page
    assert _solid(page) == ["Review the next claim"]
    assert "Steps 6 to 8 of 9. A copy saved now prints each of these as it stands." in said
    assert "0 of 23 confirmed. The report prints your name and the time beside each" in said
    with closing(connect(app.case.db)) as conn:
        for st in S.standing(conn).to_review:
            assert f"{st.name} {st.claim.text} {S.ask(st)} {st.label}" in said


def test_out_of_date_verdicts_are_said_before_a_copy_is_saved(app):
    assert _accept(app, "C05") == 2
    page = _page(app)
    said = _said(page)
    assert (
        "The verdicts are out of date. 2 decisions were made after the last update. No AI runs."
        in said
    )
    assert "A copy saved now shows the 2 decisions, but its verdicts do not count them yet." in said
    assert (
        "Re-run the verdicts first. A copy saved now prints verdicts that are out of date" in said
    )
    assert "expert evidence decisions were made after this run" in get(app, "/report/read").text
    # Claims lists C05 too, to re-run
    assert "Not finished: 3 claims need you" in said and _listed(page) == ["D03", "C16"]
    assert "C05 is not current: you accepted its record after the last update." in said
    assert _tally(page) == _summary(get(app, "/report.html").text)
    form = _between(page, '<form method="post" action="/redecide"', "</form>")
    assert 'name="next" value="/report"' in form
    app.expert = "Someone Else"
    assert "C05 is not current: an expert accepted its record" in _said(_page(app))
    app.expert = NAME
    assert post(app, "/redecide", next="/report").header("Location") == "/report"
    page = _page(app)
    assert "verdicts are out of date" not in _said(page) and "/redecide" not in page
    assert "Up to date. Last updated" in _said(page)
    assert "The case changed after it, so it is out of date." in _said(page)  # the file, above
    assert _tally(page) == _summary(get(app, "/report.html").text)


def test_a_case_with_nothing_left_but_a_re_run_has_one_button_for_it(app):
    _change(app, _decide_all)
    with closing(connect(app.case.db)) as conn:
        item = next(i.id for x in S.standing(conn).states for i in x.evidence)
    post(app, "/evidence/decide", id=item, status="dismissed", reason="Read it again.")
    page = _page(app)
    assert "Not finished: the verdicts are out of date Still open" in _said(page)
    assert _solid(page) == ["Re-run verdicts"]


def test_a_reworded_claim_asks_for_a_new_audit(app):
    def reword(conn: sqlite3.Connection) -> None:
        text = conn.execute("SELECT text FROM claims WHERE id = 'D02'").fetchone()[0]
        actions.set_claim_status(conn, "D02", ClaimStatus.EDITED, EXPERT, f"{text} As printed.")

    _change(app, reword)
    page = _page(app)
    said = _said(page)
    assert "Not finished: the verdicts need a new audit Go to Run the audit" in said
    assert "Steps 5 to 8 of 9." in said and "Run the audit again first." in said
    assert "D02 is not current: its words changed after the last audit." in said
    assert "The verdicts are out of date." not in said  # a re-run would not take it in
    assert "The claim text changed after this audit" in _said_report(app)


def _said_report(app: App) -> str:
    text = re.sub(r"<style>.*?</style>", "", get(app, "/report.html").text, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def test_each_verdict_is_confirmed_then_only_saving_is_left(app):
    _change(app, _decide_all)
    page = _page(app)
    said = _said(page)
    with closing(connect(app.case.db)) as conn:
        left = [x.claim.id for x in S.standing(conn).to_confirm]
    assert "Not finished: 22 verdicts to confirm Confirm the next verdict" in said
    assert _listed(page) == left[:5]
    assert f"href='/claim?id={left[0]}#verdict'>Confirm the next verdict</a>" in page
    assert "1 of 23 confirmed." in said and "17 more. See all on Claims" in said
    assert "Every record is decided. D03 was not tested: no check settles it." in said
    _change(app, _confirm_all)
    page = _page(app)
    said = _said(page)
    assert "Nothing waits on you: 23 of 23 verdicts confirmed" in said
    assert "Next: step 9 of 9 Save the report" in said and _solid(page) == ["Save the report"]
    assert f"23 of 23 confirmed by {NAME}." in said and _listed(page) == []
    assert "Still open" not in said
    assert _tally(page) == _summary(get(app, "/report.html").text)


def test_without_a_name_the_name_comes_first_and_the_report_says_examiner_not_named(app):
    app.expert = None
    page = _page(app)
    said = _said(page)
    assert _solid(page) == ["Continue"]
    assert "Before anything else Enter your name" in said
    assert "No name yet, so the report says" in said
    assert "examiner not named" in get(app, "/report.html").text
    form = _between(page, '<form method="post" action="/expert"', "</form>")
    assert 'name="next" value="/report"' in form
    assert post(app, "/expert", name=NAME, next="/report").header("Location") == "/report"
    assert _solid(_page(app)) == ["Review the next claim"]
    _accept(app, "C05")
    app.expert = None  # a re-run would be refused, so its button does not lead
    assert _solid(_page(app)) == ["Continue"]


def test_while_an_audit_runs_and_after_it_stops_the_page_counts_what_it_finished(
    tmp_path,
    inputs,  # noqa: F811
):
    gate = threading.Event()
    labeler = Supports(gate, hold_on="C06")
    app = App(
        home=tmp_path / "cases",
        port=PORT,
        components_for=components_for(labeler),
        extractor_for=extractor_for,
        model_check=None,
    )
    case = _make_case(app, inputs)
    with closing(connect(case.db)) as conn:
        _add_gold_claims(app, conn)
    _stipulate(app)
    case.save_settings(claim_order=["C05", "C06", "C07"])
    total = 20
    said = _said(_page(app))
    assert "No audit has run yet, so there is no verdict to report" in said
    post(app, "/audit/start", next="/run")
    job = app.jobs.current
    assert job is not None and labeler.waiting.wait(60), job  # C05 is done, C06 is being read
    try:
        page = _page(app)
        said = _said(page)
        assert "The audit is running See its progress" in said
        assert _solid(page) == ["See its progress"]
        assert f"Running now. 1 of {total} claims finished" in said
        assert "The audit is running. A copy saved now prints 19 claims with no verdict" in said
        assert "Labeling incomplete" in _tally(page) and "/redecide" not in page
        assert _tally(page) == _summary(get(app, "/report.html").text)
        post(app, "/audit/stop", next="/run")
    finally:
        gate.set()
    wait(job)
    page = _page(app)
    said = _said(page)
    assert f"Not finished: the audit stopped after 2 of {total} claims Go to Run the audit" in said
    assert "href='/setup?open=run#run'>Go to Run the audit</a>" in page
    assert "Finish the audit first. A copy saved now prints 18 claims with no verdict" in said
    assert _tally(page) == _summary(get(app, "/report.html").text)
    assert sum(_tally(page).values()) == total


# ---------------------------------------------------------------- the last copy


def test_mabillons_own_window_knows_the_copy_it_saved(window):
    """The window saves the file itself, so the page can say that it did, and when."""
    status, got, _body = _ask(window, "/report?download=1")
    assert (status, got["Location"]) == (303, "/report")
    (saved,) = downloads.downloads_folder().iterdir()
    said = _said(_ask(window, "/report")[2])
    assert f"Saved {saved.name} in your Downloads folder." in said
    last = r"Last copy: [A-Z][a-z]{2} \d+, \d{4}, \d+:\d\d [AP]M\. "
    assert re.search(last + r"Nothing has changed since\.", said)
    assert "The copy you saved prints each of these as it stands." in said
    assert f"It goes to your Downloads folder as {saved.name}." in said
    _ask(window, "/claims")  # reading on changes nothing in the case
    assert "Nothing has changed since." in _said(_ask(window, "/report")[2])
    with closing(connect(window.app.case.db)) as conn:
        item = S.open_items(S.standing(conn).to_review[1])[0].id
        actions.decide_evidence(conn, item, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
    said = _said(_ask(window, "/report")[2])
    assert re.search(last + r"The case changed after it, so it is out of date\.", said)
    assert "The copy you saved" not in said


def test_the_window_calls_the_report_saved_only_while_the_copy_is_current(window):
    _change(window.app, _decide_all)
    _change(window.app, _confirm_all)
    assert _solid(_ask(window, "/report")[2]) == ["Save the report"]
    _ask(window, "/report?download=1")
    page = _ask(window, "/report")[2]
    assert "<h2 id='save-h'>The report is saved</h2>" in page and _solid(page) == []
    assert "Save it again" in _said(page)
    # started again, Mabillon knows from the log when a copy was made, not whether it was kept
    window.app._report_saved = None
    page = _ask(window, "/report")[2]
    assert "Last copy made: " in _said(page) and "The report is saved" not in page
    assert _solid(page) == ["Save the report"]


def test_a_copy_the_window_could_not_write_is_no_copy(window):
    folder = downloads.downloads_folder()
    folder.write_text("a file where the folder should be", encoding="utf-8")
    assert _ask(window, "/report?download=1")[0] == 303
    page = _ask(window, "/report")[2]
    assert "Not saved in " in _said(page) and "Last copy" not in _said(page)
    folder.unlink()
    _ask(window, "/report?download=1")
    first = _said(_ask(window, "/report")[2])
    folder.rename(folder.with_name("moved"))
    folder.write_text("a file again", encoding="utf-8")
    _ask(window, "/report?download=1")  # not written: the last copy is the one before it
    assert re.search(r"Last copy(?: made)?: ", _said(_ask(window, "/report")[2]))
    assert "Last copy: " in first


def test_a_browser_saves_by_itself_so_the_page_says_only_that_a_copy_was_made(app):
    _change(app, _decide_all)
    _change(app, _confirm_all)
    assert "Last copy" not in _said(_page(app))
    get(app, "/report", download="1")
    page = _page(app)
    said = _said(page)
    assert "Last copy made: " in said and "Nothing has changed since." in said
    assert "Your browser saves it, in its Downloads folder unless you chose another, as" in said
    assert "The report is saved" not in said and _solid(page) == ["Save the report"]
    post(app, "/activity/report", include="1", next="/activity")  # changes what the report holds
    assert "The case changed after it, so it is out of date." in _said(_page(app))


# ---------------------------------------------------------------- what it says, and its limits


def test_every_count_is_the_reports_own_and_says_what_it_rests_on(app):
    page = _page(app)
    said = _said(page)
    assert _tally(page) == _summary(get(app, "/report.html").text)
    assert sum(_tally(page).values()) == 23 and "What it says now 23 claims" in said
    assert "5 by a check of the phone records, 1 by records an expert accepted" in said
    assert "Counts as Unproven until an expert accepts its record" in said
    assert "Not established either way. It does not mean the claim is false." in said


CHECK, NEAR, EXPERTS, COUNSEL = GROUNDS


@pytest.mark.parametrize(
    "rests, said",
    [
        ([(CHECK,), (EXPERTS,), (CHECK,)], f"2 by {CHECK}, 1 by {EXPERTS}"),
        ([(CHECK, EXPERTS), (CHECK,), (EXPERTS,)], f"1 by {CHECK}, 1 by {EXPERTS}, 1 by both"),
        # "both" is said only of the two that were named, and only where no third one was
        ([(CHECK, EXPERTS)], f"1 by {CHECK} and {EXPERTS}"),
        (
            [(CHECK, NEAR), (CHECK,), (NEAR,), (COUNSEL,)],
            f"1 by {CHECK}, 1 by {NEAR}, 1 by {COUNSEL}, 1 by {CHECK} and {NEAR}",
        ),
        ([(), (CHECK,)], f"1 by {CHECK}"),  # one an older version of the rules decided
    ],
)
def test_what_goes_against_the_contradicted_claims_is_counted(monkeypatch, rests, said):
    monkeypatch.setattr(report_page, "grounds", lambda claim: claim)
    assert report_page._against(rests) == said


def test_the_decisions_are_counted_for_each_person_who_made_them(app):
    _accept(app, "C05")

    def counsel(conn: sqlite3.Connection) -> None:
        st = next(x for x in S.standing(conn).states if x.claim.id == "C16")
        conn.execute(
            "INSERT INTO evidence_reviews (id, evidence_id, seq, reviewer_kind, reviewer, status,"
            " reason, decided_at_utc) VALUES ('rv:c', ?, 99, 'counsel', ?, 'counsel_accepted',"
            " 'Fits.', '2020-01-01T00:00:00Z')",
            (S.open_items(st)[0].id, "counsel:Dana <b>Reyes</b>"),
        )

    _change(app, counsel)
    with closing(connect(app.case.db)) as conn:
        by = dict(
            conn.execute(
                "SELECT reviewer, COUNT(*) FROM evidence_reviews WHERE reviewer_kind != 'ai'"
                " GROUP BY reviewer"
            )
        )
    said = _said(_page(app))
    assert by.pop(EXPERT) == 2 and by["counsel:Dana <b>Reyes</b>"] == 1 and len(by) == 3
    assert f"Of the {sum(by.values()) + 2} decisions on records, 2 are by {NAME}, " in said
    for who, n in by.items():
        kind, name = who.split(":", 1)
        assert f"{n} by {'counsel ' if kind == 'counsel' else ''}{name}" in said


CURATED = "chose which records went in, so {} cannot show that something is absent."
UNKNOWN = "every record, so {} cannot show that something is absent."


@pytest.mark.parametrize(
    "files, says, never",
    [
        (("full_extraction", "full_extraction"), [], ["curated", "Mabillon cannot tell"]),
        (
            ("curated_report", "curated_report"),
            ["Both phone files are curated reports: whoever made them " + CURATED.format("they")],
            ["Mabillon cannot tell"],
        ),
        (
            ("curated_report", "full_extraction"),
            ["1 of 2 phone files is a curated report: whoever made it " + CURATED.format("it")],
            ["Mabillon cannot tell"],
        ),
        (
            ("curated_report", "unknown"),
            [
                "1 of 2 phone files is a curated report: whoever made it " + CURATED.format("it"),
                "Mabillon cannot tell whether 1 of 2 phone files holds " + UNKNOWN.format("it"),
            ],
            [],
        ),
        (
            ("unknown", "unknown"),
            ["Mabillon cannot tell whether both phone files hold " + UNKNOWN.format("they")],
            ["curated"],
        ),
    ],
)
def test_the_limits_on_absence_are_the_ones_the_report_prints(app, files, says, never):
    def cover(conn: sqlite3.Connection) -> None:
        ids = [r[0] for r in conn.execute("SELECT id FROM sources WHERE kind != 'govdoc'")]
        for sid, fidelity in zip(ids, files, strict=True):
            conn.execute("UPDATE sources SET fidelity = ? WHERE id = ?", (fidelity, sid))

    _change(app, cover)
    page = _page(app)
    limits = _said("<main>" + _between(page, "<ul class='rep-limits'>", "</ul>"))
    printed = _said_report(app).split("Limitations", 1)[1].split(" Claims ", 1)[0]
    for line in says:
        assert line in limits
    assert not any(words in limits for words in never)
    assert ("examiner-curated report" in printed) is ("curated_report" in files)
    assert ("The coverage of" in printed) is ("unknown" in files)
    assert ("Draft a request for the full extractions" in limits) is bool(says)
    assert limits.endswith(
        "A search that finds nothing does not show that something did not happen."
    )


def test_the_limits_name_who_said_who_used_each_phone(app):
    limits = _between(_page(app), "<ul class='rep-limits'>", "</ul>")
    assert "Both phone files come from an untested export format." in limits
    assert "Who used each phone is a stipulation, not a finding: " in limits
    assert "Device ownership is a stipulation, not a finding." in _said_report(app)
    with closing(connect(app.case.db)) as conn:
        for (name,) in conn.execute(
            "SELECT p.name FROM stipulations s JOIN persons p ON p.id = s.person_id"
        ):
            assert f'<span class="q">{html.escape(name)}</span>' in limits
    _change(app, lambda c: c.execute("UPDATE stipulations SET status = 'rejected'"))
    limits = _between(_page(app), "<ul class='rep-limits'>", "</ul>")
    gone = "What was said of who used each phone was withdrawn, so a finding that names a person"
    assert gone in limits
    assert "No device-ownership stipulation stands." in _said_report(app)
    _change(app, lambda c: c.execute("DELETE FROM stipulations"))
    limits = _between(_page(app), "<ul class='rep-limits'>", "</ul>")
    assert "Nobody has said who used each phone, so a finding that names a person" in limits
    assert "No device-ownership stipulation was recorded." in _said_report(app)


def test_an_untested_format_is_a_limit_only_while_a_file_has_one(app):
    with closing(connect(app.case.db)) as conn:
        held = S.held(conn)
        assert held.untested == 2
        tested = report_page._main_limits(conn, replace(held, untested=0))
        one = report_page._main_limits(conn, replace(held, untested=1))
    assert not any("untested" in x for x in tested)
    assert one[0].startswith("1 of 2 phone files comes from an untested export format.")


@pytest.mark.parametrize("included", [False, True])
def test_the_parts_it_names_are_the_reports_headings_in_order(app, included):
    if included:
        post(app, "/activity/report", include="1", next="/activity")
    page = _page(app)
    named = re.findall(r"<dt>(.*?)</dt>", _between(page, "<dl class='k-facts rep-parts'>", "</dl>"))
    flat = [html.unescape(x) for part in named for x in part.split(", ")]
    heads = re.findall(r"<h2[^>]*>(.*?)</h2>", get(app, "/report.html").text)
    heads = [html.unescape(x) for x in heads if included or x != "Examiner activity"]
    assert len(flat) == len(heads)
    assert all(head.startswith(part) for part, head in zip(flat, heads, strict=True))
    assert f"what it holds {len(named)} " in _said(page)
    is_in = "is included. Anyone who reads the report sees it." in _said(page)
    assert is_in is included


# ---------------------------------------------------------------- before an audit


def _first(tmp_path: Path) -> App:
    app = App(
        home=tmp_path / "cases",
        port=PORT,
        expert=NAME,
        extractor_for=extractor_for,
        model_check=None,
    )
    post(app, "/case/new", name="United States v. Petrov (synthetic)")
    return app


def test_an_empty_case_offers_no_report_and_names_the_first_step(tmp_path):
    app = _first(tmp_path)
    page = _page(app)
    said = _said(page)
    assert "No audit has run yet, so there is no verdict to report" in said
    assert "Next is step 1 of 9: the files." in said and _solid(page) == ["Add the files"]
    assert "Save the report" not in said and "What you can read already" not in said


def test_before_an_audit_the_page_counts_what_the_other_pages_found(
    tmp_path,
    inputs,  # noqa: F811
):
    app = _first(tmp_path)
    assert send_file(app, inputs["affidavit"], "govdoc").status == 303
    said = _said(_page(app))
    assert "You can save a report now, without verdicts. It says that no audit has run." in said
    assert "What you can read already" not in said  # nothing to compare the document with yet
    for sid in ("item1", "item2"):
        assert send_file(app, inputs[sid], "report").status == 303
    page = _page(app)
    said = _said(page)
    with closing(connect(app.case.db)) as conn:
        views = compute(conn, Settings())
    status = [r.status for r in views.rows]
    assert (len(status), status.count("differs"), status.count("order")) == (19, 1, 1)
    assert (
        "Of 19 dates and times in the document, 1 has its record at another time and 1 gives "
        "another order than the records" in said
    )
    n = int(re.search(r"(\d+) stretches of 3 days or more with no records in one app", said)[1])
    assert n == sum(1 for g in views.gaps if g.series.scope != "thread")
    n = re.search(r"(\d+) messages sent around the document's quotes are not quoted in it", said)[1]
    assert re.search(rf"\b{n} messages\b", _said(get(app, "/selection").text))
    assert "so these pages cover what was supplied, and cannot show that something is" in said
    assert page.count("class='banner'") == 1 and "untested export format" in said
    assert "You can save these now, as a report without verdicts." in said
    assert "No audit has run" in get(app, "/report.html").text
    assert "The saved file is not encrypted, even when the case is." in said


def test_a_large_case_is_not_counted_before_its_audit(tmp_path, inputs, monkeypatch):  # noqa: F811
    """The comparisons read every message, so a large case names what each page checks."""

    def never(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise AssertionError("counted")

    app = _first(tmp_path)
    for sid, kind in (("affidavit", "govdoc"), ("item1", "report")):
        assert send_file(app, inputs[sid], kind).status == 303
    monkeypatch.setattr(report_page, "COUNTED", 10)
    monkeypatch.setattr(report_page, "compute", never)
    monkeypatch.setattr(report_page, "selection_audit", never)
    said = _said(_page(app))
    assert "Each date and time in the document, next to the records" in said
    assert "The phone file is a curated report" in said


def test_a_case_whose_claims_were_all_removed_says_it_has_none(app):
    _change(app, lambda c: c.execute("UPDATE claims SET status = 'removed'"))
    page = _page(app)
    assert "This case has no claims, so there is no verdict to report" in _said(page)
    assert "Next is step 3 of 9: the claims." in _said(page) and _solid(page) == ["Go to Claims"]


# ---------------------------------------------------------------- words that are not Mabillon's


def test_names_show_as_written_whatever_words_or_markup_they_hold(app):
    """A case, a person, a phone and an examiner may be called anything. Their names are cited
    text on the page, never markup, and never a reason to refuse it."""
    app.case.save_settings(name="Deleted accounts of the <i>leader</i>")
    app.expert = "Lee Leader <b>x</b>"

    def rename(conn: sqlite3.Connection) -> None:
        conn.execute("UPDATE persons SET name = 'The Leader <i>x</i>' WHERE name LIKE 'Daniel%'")
        conn.execute("UPDATE devices SET label = 'Deleted phone <u>1</u>' WHERE id = 'dev:item1'")

    _change(app, rename)
    page = _page(app)
    said = _said(page)
    assert "The Leader <i>x</i>, Deleted phone <u>1</u>." in said
    assert "Prepared by Lee Leader <b>x</b>." in said
    assert "mabillon-report-deleted-accounts-of-the-i-leader-i-" in said
    assert "<i>" not in page and "<u>" not in page and "<b>x" not in page


def test_a_saved_file_named_with_a_word_mabillon_never_prints_still_gets_its_page(window):
    """The message after saving names the file, and the file's name holds the case's."""
    window.app.case.save_settings(name="Deleted accounts")
    status, got, _body = _ask(window, "/report?download=1")
    assert (status, got["Location"]) == (303, "/report")
    status, _got, page = _ask(window, "/report")
    assert status == 200 and "Saved the report in your Downloads folder." in _said(page)
    (saved,) = downloads.downloads_folder().iterdir()
    assert saved.name.startswith("mabillon-report-deleted-accounts-")
    assert f"as {saved.name}." in _said(page)
    folder = downloads.downloads_folder()
    saved.unlink()
    folder.rmdir()
    folder.write_text("a file where the folder should be", encoding="utf-8")
    _ask(window, "/report?download=1")
    assert _ask(window, "/report")[0] == 200

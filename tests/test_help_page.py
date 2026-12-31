"""Help (/help): what it says with a case open and with none, the case's next step, Find, the words
on one page, the way back to the page someone came from, and that what it says follows the code.

The demo case (synthetic case01, scripted answers, no model); a first case is walked through the
screen's own forms."""

from __future__ import annotations

import html
import json
import re
import sqlite3
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.audit import testability
from core.audit._local_model import SENT_ACTION
from core.casework import cases
from core.casework.jobs import Job
from core.contracts import ClaimStatus, ClaimType, EvidenceStatus, ProvenanceTier, Stance
from core.db import connect
from core.encryption import CaseLocked
from core.ingest import tested
from core.report.html import TIER_WORDS
from core.review import actions, audit_log, flags, status
from core.review.redecide import redecide
from core.selection.audit import EXCHANGE_GAP
from core.support import bug_report
from core.timeline.check import STATUS_TEXT
from core.timeline.settings import DEFAULT_TOLERANCE_MIN
from eval import demo
from eval import first_case_standin as standin
from tests.test_chain_on_open import tamper
from tests.test_start_case import answer_zones, get, post, send_file, wait
from ui import help_pages, help_words
from ui import standing as S
from ui.app import App, Request
from ui.css.help import CSS
from ui.icons import icon
from ui.pages import PRIMARY_TABS, TAB_GROUPS, Page

PORT = 8765
ME = "Test Examiner"
EXPERT = f"expert:{ME}"
OWN = f"http://127.0.0.1:{PORT}"
UI = Path(__file__).resolve().parents[1] / "ui"


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory) -> Path:
    """The demo case after its audit: 23 claims, 3 wait for the examiner."""
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    return case.db


@pytest.fixture
def db(demo_db: Path, tmp_path: Path) -> Path:
    """A copy of it, which a test may change."""
    copy = tmp_path / "case.db"
    source, target = connect(demo_db), sqlite3.connect(copy)
    source.backup(target)
    source.close()
    target.close()  # Windows does not let a test take away a file that is still open
    return copy


@pytest.fixture
def app(db: Path) -> App:
    return App(db, ME, port=PORT, model_check=None)


@pytest.fixture
def no_case(tmp_path: Path) -> App:
    return App(home=tmp_path / "cases", port=PORT, expert=ME, model_check=None)


def _plain(markup: str) -> str:
    """Markup as someone reads it: a mark inside a sentence adds no space, a new block does."""
    inline = re.sub(r"</?(?:a|b|cite|i|span|strong)\b[^>]*>", "", markup)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", inline)).split())


def _words(page: str) -> str:
    """The page's main column as someone reads it."""
    return _plain(page.split("<main", 1)[1].split(">", 1)[1].split("</main>", 1)[0])


def _state(page: str) -> tuple[str, str, str]:
    """The line that says how the case stands: its words, its button and where that goes."""
    found = re.search(r"<div class=(?:'k-state'|k-state)>(.*?)</div>", page, re.S)
    if found is None:
        return "", "", ""
    line = found[1]
    words = re.search(r"<p[^>]*>(.*?)</p>", line, re.S)
    button = re.search(r"<a class='button primary' href='([^']+)'>([^<]+)</a>", line)
    assert words is not None and button is not None, line
    text = re.sub(r"<[^>]+>", "", words[1])
    return html.unescape(text), html.unescape(button[2]), html.unescape(button[1])


def _steps(page: str) -> list[tuple[str, str]]:
    """Each of the nine steps: "now", "done" or "", and where it leads ("" when it is no link)."""
    rows = page.split("<ol class='hlp-steps'>", 1)[1].split("</ol>", 1)[0].split("<li")[1:]
    out = []
    for row in rows:
        mark = "now" if "aria-current='step'" in row else "done" if "k-mark done" in row else ""
        href = re.search(r"href='([^']+)'", row)
        out.append((mark, html.unescape(href[1]) if href else ""))
    return out


def _fold(page: str, id: str) -> str:
    """One fold's whole markup, by its address."""
    found = re.search(rf"<details id='{id}'.*?</details>", page, re.S)
    assert found is not None, id
    return found[0]


def _log(db: Path, action: str, n: int) -> None:
    conn = connect(db)
    for i in range(n):
        audit_log.append(conn, datetime(2026, 12, 1, tzinfo=UTC), "system", action, {"n": i})
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- with no case open


def test_with_no_case_open_help_answers_everything_and_says_nothing_about_a_case(no_case):
    r = get(no_case, "/help")
    assert r.status == 200
    page = r.text
    assert _state(page) == ("", "", "")
    assert _steps(page) == [("", "")] * 9  # what the steps are, with no place in them and no link
    assert len(re.findall(r"<details id='q-", page)) == 18
    # only what opens without a case is linked
    main = page.split("<main", 1)[1]
    links = {html.unescape(h).split("#")[0] for h in re.findall(r"href='([^']+)'", main)}
    links = {h for h in links if not h.startswith("mailto:")}
    assert links == {"/help", "/help?words=1", "/help/bug-report.json", "/cases", "/account"}
    assert all(get(no_case, h.split("?")[0]).status == 200 for h in links)
    assert "audit log holds" not in _words(page) and "id='flags'" not in page
    assert "No case is open, so it describes this Mabillon install only." in _words(page)


# ---------------------------------------------------------------- the case's next step


def test_help_names_the_next_step_of_a_first_case_from_its_files_to_its_records(
    tmp_path, monkeypatch
):
    """The same step Case overview names, one button to it, and its place among the nine. The
    steps an audit has to come before are no links until there is one."""
    for name in ("ANTHROPIC_API_KEY", "MABILLON_ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    app = App(
        home=tmp_path / "cases",
        port=PORT,
        expert=ME,
        components_for=standin.components_for,
        extractor_for=standin.extractor_for,
        model_check=None,
        cloud_config=tmp_path / "cloud.json",
    )

    def now(words: str, act: str, step: int, href: str = "", audited: bool = False) -> None:
        page = get(app, "/help").text
        line = _state(page)
        assert line == (words, act, href or S.HREF[step])
        steps = _steps(page)
        assert [mark for mark, _ in steps].index("now") == step - 1
        assert [mark for mark, _ in steps[: step - 1]] == ["done"] * (step - 1)
        assert all(there for _, there in steps[:5])
        assert any(there for _, there in steps[5:]) == audited
        # Case overview holds the question itself, so its button leads down the page
        there = html.escape(line[2].removeprefix("/") if line[2] == S.ZONES else line[2])
        assert f"href='{there}'>{act}<" in get(app, "/").text  # as Case overview

    files = standin.write_inputs(tmp_path / "inputs")
    post(app, "/case/new", name="First case")
    now("This case has no files yet", "Add the files", S.FILES)
    send_file(app, files["affidavit"], "govdoc")
    now("This case needs one more file", "Add the files", S.FILES)
    for key, path in files.items():
        if key != "affidavit":
            send_file(app, path, "report")
    now("The AI has nowhere to run yet", "Choose where the AI runs", S.AI)
    post(app, "/cloud/case", mode="fast", allowed="1")
    post(app, "/cloud/key", api_key="sk-ant-api03-a-dummy-that-is-not-a-real-key")
    now("The document is not split into claims yet", "Go to Claims", S.CLAIMS)
    post(app, "/claims/propose")
    wait(app.jobs.current)
    conn = connect(app.case.db)
    claims = [r[0] for r in conn.execute("SELECT id FROM claims")]
    now(f"{len(claims)} proposed claims wait for you to check", "Check the claims", S.CLAIMS)
    for cid in claims[1:]:
        actions.set_claim_status(conn, cid, ClaimStatus.ACCEPTED, EXPERT)
    now("1 proposed claim waits for you to check", "Check the claims", S.CLAIMS)
    actions.set_claim_status(conn, claims[0], ClaimStatus.ACCEPTED, EXPERT)
    now("A phone has no named user yet", "Say who used each phone", S.PHONES)
    owners = json.loads((tmp_path / "inputs" / "owners.json").read_text(encoding="utf-8"))
    for dev, src in conn.execute("SELECT id, source_id FROM devices").fetchall():
        post(app, "/stipulate", device=dev, person=owners[src])
    conn.close()
    now("Everything is ready for the audit", "Go to Run the audit", S.AUDIT)
    post(app, "/audit/start")
    wait(app.jobs.current)
    waits = "Results wait for your answers about 2 phones' time zones"
    now(waits, "Go to the questions", S.AUDIT, S.ZONES, audited=True)
    answer_zones(app)
    now("The verdicts need a new audit", "Go to Run the audit", S.AUDIT, audited=True)
    post(app, "/audit/start")
    wait(app.jobs.current)
    page = get(app, "/help").text
    words, act, href = _state(page)
    assert re.fullmatch(r"\d+ claims need you", words) and act == "Review the next claim"
    steps = _steps(page)
    assert [mark for mark, _ in steps] == ["done"] * 5 + ["now"] + [""] * 3
    assert all(href for _, href in steps)


def test_the_button_opens_the_first_claim_claims_lists(app):
    first = re.search(r"id='need-([^']+)'", get(app, "/claims").text)[1]
    assert _state(get(app, "/help").text) == (
        "3 claims need you",
        "Review the next claim",
        f"/claim?id={first}",
    )


def test_a_decision_then_a_change_then_the_last_confirmation_move_the_next_step(app, db):
    """Verdicts out of date, a new audit needed, verdicts to confirm, and the report."""
    conn = connect(db)
    st = S.standing(conn)
    item = next(i for x in st.to_review for i in S.open_items(x))
    actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
    page = get(app, "/help").text
    assert _state(page) == (
        "The verdicts are out of date",
        "Re-run verdicts, on Claims",
        "/claims",
    )
    assert "You made 1 evidence decision after the last update." in _words(page)
    # the box with that button is on Claims now, and the answer about it says so
    assert ">Re-run verdicts, on Claims</a>" in _fold(page, "q-update")
    assert ">Re-run verdicts</button>" in get(app, "/claims").text
    for x in S.standing(conn).to_review:
        for each in S.open_items(x):
            actions.decide_evidence(conn, each.id, EvidenceStatus.ACCEPTED, EXPERT, "Read it.")
        if x.agent_waiting:
            p = testability.proposals(conn, st.run)[x.claim.id]
            actions.decide_repair(conn, x.claim.id, p.run_id, p.attempt, False, EXPERT, "No.")
    redecide(conn, EXPERT)
    st = S.standing(conn)
    page = get(app, "/help").text
    assert _state(page)[0] == f"{len(st.waiting)} claim needs you"  # one: it cannot be tested
    assert ">Open Claims</a>" in _fold(page, "q-update")
    actions.confirm_verdict(conn, st.to_review[0].claim.id, EXPERT, "Checked by hand.")
    st = S.standing(conn)
    page = get(app, "/help").text
    assert _state(page) == (
        "22 of 23 verdicts wait for you to confirm them",
        "Confirm the next verdict",
        f"{S.claim_href(st.next_claim)}#verdict",
    )
    assert "See the claims that need you" not in page  # none is left to review
    for x in st.to_confirm[1:]:
        actions.confirm_verdict(conn, x.claim.id, EXPERT, "Read it.")
    page = get(app, "/help").text
    assert _state(page)[0] == "1 of 23 verdicts waits for you to confirm it"
    actions.confirm_verdict(conn, st.to_confirm[0].claim.id, EXPERT, "Read it.")
    page = get(app, "/help").text
    assert _state(page) == ("Every verdict is confirmed", "Go to the report", "/report")
    assert [mark for mark, _ in _steps(page)][-1] == "now"
    # a person added after the audit: only a new audit reads the records with them
    actions.add_person(conn, "Someone New", EXPERT)
    conn.close()
    page = get(app, "/help").text
    assert _state(page)[:2] == ("The verdicts need a new audit", "Go to Run the audit")


@pytest.mark.parametrize(
    "partial, judged, states, said",
    [
        (True, 1, 1, "The audit has finished 1 of 1 claim"),
        (True, 5, 20, "The audit has finished 5 of 20 claims"),
        (False, 19, 20, "1 claim has no verdict yet"),
        (False, 1100, 2200, "1,100 claims have no verdict yet"),
    ],
)
def test_an_audit_that_left_claims_out_says_how_many(partial, judged, states, said):
    st = SimpleNamespace(run={}, partial=partial, judged=(0,) * judged, states=(0,) * states)
    assert help_pages._audit_words(st) == said


def test_while_a_job_works_on_the_next_step_the_shared_notice_says_it_once(app, no_case):
    """An audit that runs is named with its count and its link above every page; Help does not say
    it a second time, and still shows which step it is."""
    app.jobs.current = Job("audit", app.case.db, done=5, total=23)
    page = get(app, "/help").text
    assert _state(page) == ("", "", "")
    assert _words(page).count("audit is running") == 1
    assert "The audit is running: 5 of 23 claims finished." in _words(page)
    assert _steps(page)[4][0] == "now"
    assert "See the audit's progress" in html.unescape(_fold(page, "q-close"))
    # a job that has nothing to do with the next step does not hide it
    post(no_case, "/case/new", name="First case")
    no_case.jobs.current = Job("propose", no_case.case.db, done=5, total=17)
    page = get(no_case, "/help").text
    assert "The model is proposing claims: 5 of 17" in _words(page)
    assert _state(page)[0] == "This case has no files yet"


def test_without_a_name_the_name_is_the_next_step(app):
    app.expert = None
    page = get(app, "/help").text
    assert _state(page) == ("Your name is not entered yet", "Enter your name", "/")
    assert _steps(page)[5][0] == "now"  # where the case stands does not depend on it
    assert "Start reviewing" in get(app, "/").text  # where that button leads


# ---------------------------------------------------------------- links into the case


def test_the_answers_link_to_what_the_case_holds_and_every_link_opens(app):
    page = get(app, "/help").text
    assert "/claim?id=D03'>One not tested: D03<" in _fold(page, "q-unproven")
    # an example the answer is true of: contradicted by a check, with nothing decided on it
    shown = re.search(r"/claim\?id=([^']+)'>An example: ", _fold(page, "q-contradicted"))[1]
    conn = connect(app.case.db)
    x = next(x for x in S.standing(conn).states if x.claim.id == shown)
    conn.close()
    assert x.label == "Contradicted" and x.decision.cited_check_ids
    assert not x.decision.cited_evidence_ids and not x.expert_decided
    main = page.split("<main", 1)[1]
    hrefs = {html.unescape(h) for h in re.findall(r"href='([^']+)'", main)}
    for href in sorted(h for h in hrefs if not h.startswith("mailto:")):
        where, _, place = href.partition("#")
        path, _, asked = where.partition("?")
        query = dict(x.split("=", 1) for x in asked.split("&") if x)
        r = get(app, path, **{k: v.replace("%3A", ":") for k, v in query.items()})
        assert r.status == 200, href
        if place:
            assert re.search(rf"id=['\"]?{re.escape(place)}['\" >]", r.text), href


def test_every_address_the_app_links_to_on_help_is_there_once(app):
    """/help#words and the others, from any page, and the ones saved from before."""
    page = get(app, "/help").text
    ids = re.findall(r" id='([^']+)'", page.split("<main", 1)[1])
    assert len(ids) == len(set(ids))
    linked = {"words", "bug-report", "about", "support", "flags"}
    for source in UI.rglob("*.py"):
        linked |= set(re.findall(r"/help#([a-z0-9-]+)", source.read_text(encoding="utf-8")))
    assert linked <= set(ids), linked - set(ids)


# ---------------------------------------------------------------- counts from the case


@pytest.mark.parametrize(
    "n, said",
    [
        (0, "Nothing from this case: its audit log holds no request to the cloud."),
        (1, "This case's audit log holds 1 request to the cloud, word for word."),
        (1312, "This case's audit log holds 1,312 requests to the cloud, each word for word."),
    ],
)
def test_what_was_sent_to_the_cloud_is_counted_in_this_cases_own_log(app, n, said):
    _log(app.case.db, SENT_ACTION, n)
    answer = html.unescape(_fold(get(app, "/help").text, "q-cloud"))
    assert said in answer
    if n:
        assert "Nothing from this case" not in answer


def test_the_flags_stand_in_one_fold_with_the_same_words_and_download_as_before(app):
    fold = _fold(get(app, "/help").text, "flags")
    assert "<summary>In a pilot? Share your flags as counts</summary>" in fold
    assert "This case has 0 flags." in fold
    conn = connect(app.case.db)
    flags.add_flag(conn, "C05", flags.VERDICT, EXPERT, should_be="supported", note="Marmalade.")
    flags.add_flag(conn, "C04", flags.VERDICT, EXPERT, should_be="supported")
    flags.add_flag(conn, "C05", flags.MISSED_RECORD, EXPERT, record="Tangerine.")
    conn.close()
    fold = _fold(get(app, "/help").text, "flags")
    assert "This case has 3 flags: missed record 1, disagree with the verdict 2." in fold
    assert "Marmalade" not in fold and "Tangerine" not in fold  # counts, never what was written
    assert "Flags never change a verdict." in fold and "Nothing is sent." in fold
    assert "no case text, names or ids" in fold
    # it reads and records nothing, so it is a plain GET
    assert "<form method='get' action='/flags/summary.json'" in fold
    assert "name='pilot' maxlength='60'" in fold
    saved = get(app, "/flags/summary.json", pilot="Pilot A")
    assert saved.status == 200 and json.loads(saved.text)["pilot"] == "Pilot A"


# ---------------------------------------------------------------- the way back


@pytest.fixture(scope="module")
def shown(demo_db: Path) -> help_pages.Here:
    """What Help reads of the demo case."""
    conn = connect(demo_db)
    try:
        return help_pages.here(conn, (), busy=False)
    finally:
        conn.close()


HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


def _back(referer: str | None, here: help_pages.Here | None) -> str:
    """The way back from Help for a browser that names this page: its address and its words."""
    link = help_pages.way_back(referer, HOSTS, here)
    found = re.fullmatch(r"<a href='([^']*)'>(.*?)</a>", link, re.S)
    assert found is not None or link == ""
    return f"{html.unescape(found[1])} {_plain(found[2])}" if found else ""


@pytest.mark.parametrize(
    "came, back",
    [
        ("/claim?id=C05", "/claim?id=C05 Back to C05"),
        ("/claims", "/claims Back to Claims"),
        ("/claims?q=stash&open=con", "/claims?q=stash&open=con Back to Claims"),
        ("/", "/ Back to the case"),
        ("/setup?open=model", "/setup?open=model Back to Set up and run"),
        ("/run", "/run Back to Audit progress"),
        ("/account", "/account Back to Settings"),
        ("/cases", "/cases Back to Cases"),
        ("/evidence?item=e1&next=//evil.example", "/evidence?item=e1 Back to the record"),
    ],
)
def test_help_leads_back_to_the_page_it_was_opened_from(shown, came, back):
    """Named as the menu names it, or by the claim's own name; only what the page showed is asked
    for again."""
    assert _back(OWN + came, shown) == back
    assert _back(f"http://localhost:{PORT}{came}", shown) == back


@pytest.mark.parametrize(
    "referer",
    [
        None,
        "https://evil.example/claims",
        "http://evil.example/claims",
        f"http://127.0.0.1:{PORT + 1}/claims",  # another program on this computer
        f"https://127.0.0.1:{PORT}/claims",
        f"http://127.0.0.1:{PORT}@evil.example/claims",
        "//evil.example/claims",
        "javascript:alert(1)",
        "http://[",  # not an address at all
        OWN,
        f"{OWN}/help",
        f"{OWN}/help?q=absence",
        f"{OWN}/nowhere",
        f"{OWN}/claims/../../etc",
        f"{OWN}/claim?id=C99",  # no such claim
        f"{OWN}/claim",
        f"{OWN}//evil.example",
    ],
)
def test_help_offers_no_way_back_it_does_not_know(shown, referer):
    assert _back(referer, shown) == ""


def test_with_no_case_open_only_pages_that_open_without_one_lead_back():
    assert _back(f"{OWN}/claims", None) == "" and _back(f"{OWN}/", None) == ""
    assert _back(f"{OWN}/cases", None) == "/cases Back to Cases"
    assert _back(f"{OWN}/account", None) == "/account Back to Settings"


def test_the_way_back_stands_over_the_title_and_holds_nothing_a_request_wrote(app):
    def page(referer: str) -> str:
        headers = {"host": f"127.0.0.1:{PORT}", "referer": referer}
        return app.handle(Request("GET", "/help", {}, headers)).text

    text = page(f"{OWN}/claim?id=C05")
    assert text.index("Back to C05</a>") < text.index("<h1>Help</h1>")
    text = page(f"{OWN}/claims?q=%27%3E%3Cscript%3Ealert(1)%3C/script%3E")
    assert "Back to Claims" in text and "<script" not in text
    assert "Back to" not in page("https://evil.example/claims")


# ---------------------------------------------------------------- Find


def _found(app: App, typed: str) -> tuple[str, list[str], list[str]]:
    """What Find says it found, the questions and the words, in the order they are drawn."""
    page = get(app, "/help", q=typed).text
    line = re.search(r"<div class=(?:'k-state'|k-state)>(.*?)</div>", page, re.S)
    assert line is not None and "<a href='/help'>Show all of Help</a>" in line[1]
    said = re.sub(r"<[^>]+>", "", line[1]).replace("Show all of Help", "").strip()
    rows = page.split("<dl class='hlp-words hlp-bare'>", 1)[1:]
    words = re.findall(r"<div id='w-[^']*'><dt[^>]*>(.*?)</dt>", rows[0]) if rows else []
    return (
        html.unescape(said),
        [html.unescape(x) for x in re.findall(r"<details id='q-([^']+)'", page)],
        [_plain(w.split("<small>")[0]) for w in words],
    )


def test_find_reads_the_questions_their_answers_and_the_words(app):
    said, questions, words = _found(app, "absence")
    assert said == "1 question and 3 words for “absence”"
    assert questions == ["curated"]
    assert words == ["absence", "cannot show absence", "Absence not checked"]
    page = get(app, "/help", q="absence").text
    assert "<details id='q-curated' open>" in page  # the answer is read at once
    assert "value='absence'" in page and "The nine steps" not in page
    # in any case, and without the small words and the question mark of a sentence
    for typed in ("ABSENCE", " absence ", "what is absence?", "“Absence”"):
        assert _found(app, typed)[1:] == (questions, words), typed
    # a word its text holds comes after one that is called that
    assert _found(app, "unproven")[2][:2] == ["Unproven", "Unproven, not tested"]
    # every word typed has to be there
    assert _found(app, "cloud opus")[1:] == ([], ["Fast: Opus"])
    # a word people use for it, which Help does not print
    assert _found(app, "password")[1:] == (["passphrase"], ["passphrase", "recovery key"])


def test_find_opens_up_to_three_answers_and_leaves_more_shut(app):
    page = get(app, "/help", q="supported").text
    assert len(re.findall(r"<details id='q-", page)) > help_pages.ANSWERS_OPEN
    assert not re.findall(r"<details id='q-[a-z]+' open>", page)


def test_nothing_found_says_where_help_looked_and_where_claims_are_found(app, no_case):
    page = get(app, "/help", q="banana").text
    words = _words(page)
    assert "No question and no word for “banana”" in words
    assert "Help looked in its 18 questions, their answers and its 103 words." in words
    assert "To find a claim by its name or wording, use" in words
    assert "use Claims" not in _words(get(no_case, "/help", q="banana").text)


@pytest.mark.parametrize("typed", ["deleted messages", "the gang leader", "guilty"])
def test_any_word_can_be_looked_for(app, typed):
    """Mabillon never says these words itself; what someone types is their own."""
    r = get(app, "/help", q=typed)
    assert r.status == 200 and f"“{typed}”" in _words(r.text)


def test_what_is_typed_is_text_never_markup(app):
    page = get(app, "/help", q="'><script>alert(1)</script>").text
    assert "<script" not in page and "&lt;script&gt;" in page
    assert get(app, "/help", q="x" * 5000).text.count("x" * 100) == 2  # its box and its line
    assert "x" * 101 not in get(app, "/help", q="x" * 5000).text


@pytest.mark.parametrize("typed", ["", "   "])
def test_an_empty_search_is_the_whole_of_help(app, typed):
    assert "The nine steps of a case" in get(app, "/help", q=typed).text


def test_find_and_the_words_page_store_nothing_and_build_no_bug_report(app, monkeypatch):
    def refuse() -> str:
        raise AssertionError("not needed here")

    count = "SELECT COUNT(*) FROM audit_log"
    conn = connect(app.case.db)
    before = conn.execute(count).fetchone()[0]
    monkeypatch.setattr(app, "_bug_report", refuse)
    assert get(app, "/help", q="absence").status == 200
    assert get(app, "/help", words="1").status == 200
    assert conn.execute(count).fetchone()[0] == before
    conn.close()


# ---------------------------------------------------------------- the words


def test_the_words_page_shows_every_word_once_with_nothing_shut(app):
    page = get(app, "/help", words="1").text
    main = page.split("<div class='pg-help'>", 1)[1]
    assert "<details" not in main and "<h1>What the words mean</h1>" in main
    assert re.findall(r"<h2>([^<]+)</h2>", main) == [g.title for g in help_words.GROUPS]
    keys = re.findall(r"<div id='(w-[^']+)'><dt", main)
    assert keys == [w.key for g in help_words.GROUPS for w in g.words]
    assert len(set(keys)) == len(keys) == help_words.COUNT == 103
    whole = html.unescape(main)
    assert all(w.means in whole for g in help_words.GROUPS for w in g.words)
    # Help itself holds the same words, in folds; a shut one names the words in it
    text = html.unescape(get(app, "/help").text)
    assert all(w.means in text for g in help_words.GROUPS for w in g.words)
    assert re.search(r"<h2[^>]*>What the words mean</h2>\s*<span[^>]*>103</span>", text)


class _Marks(HTMLParser):
    """The class of each verdict in the glossary, by its name."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.css: dict[str, str] = {}
        self._cls = ""
        self._in = False
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        cls = dict(attrs).get("class") or ""
        if tag == "span" and cls.startswith("verdict"):
            self._cls = cls
        self._in = tag == "span" and cls == "w"

    def handle_data(self, data: str) -> None:
        if self._in and self._cls:
            self.css[data] = self._cls
            self._cls = ""


def test_a_verdict_in_the_glossary_has_the_mark_it_has_on_claims(app):
    """The full tick belongs to expert-confirmed alone: a meaning is never drawn stronger here
    than the claim it explains."""
    verdicts = _fold(get(app, "/help").text, "g-verdicts")
    css = _Marks(verdicts).css
    assert css[status.SUPPORTED_EXPERT] == "verdict v-sup v-earned"
    assert css[status.SUPPORTED_CHECKED] == "verdict v-supchk v-earned"
    assert css[status.SUPPORTED_COUNSEL] == "verdict v-supcou v-earned"
    assert css["Contradicted"].startswith("verdict v-con")
    assert css["Unproven"].startswith("verdict v-unp")
    assert verdicts.count(icon("check-ring")) == 1
    claims = get(app, "/claims").text
    on_claims = {c for c in re.findall(r"class='(verdict [^']+)'", claims)}
    assert css["Contradicted"] in on_claims and css["Unproven"] in on_claims


def test_the_glossary_follows_the_code_it_explains():
    """A word the code prints from one constant is spelled as that constant, and a number in a
    meaning is the number the code uses."""
    words = {w.name: w.means for g in help_words.GROUPS for w in g.words}
    group = {g.key: [w.name for w in g.words] for g in help_words.GROUPS}
    assert group["tiers"] == [str(t) for t in ProvenanceTier]
    assert group["kinds"] and set(group["kinds"]) == {t.replace("_", " ") for t in ClaimType}
    assert {str(s) for s in Stance} <= set(words)
    # one meaning can stand for two of the Timeline's labels
    assert set(STATUS_TEXT.values()) <= {x for name in group["look"] for x in name.split(", ")}
    assert status.OWNER_ONLY[0] in words and status.STALE[0] in words
    assert tested.NOT_TESTED.split(":", 1)[0] in words
    assert words["tolerance"].endswith(f"It starts at {DEFAULT_TOLERANCE_MIN}.")
    assert EXCHANGE_GAP.total_seconds() == 3600 and "an hour" in words["exchange"]
    # a page is called what the menu calls it
    menu = [name for g in TAB_GROUPS for _, name in g]
    assert {"Audit log", "Activity", "Request letter"} <= set(menu) & set(words)
    named = words["Timeline check, Quiet stretches, Selection audit, Context Restore"]
    assert all(name in menu for name in ("Timeline", "Gaps", "Selection", "Exhibits"))
    assert "Timeline, Gaps, Selection and Exhibits" in named


def test_help_never_says_that_a_re_run_is_always_enough(app):
    """It is refused after a change to something the audit reads (core/review/redecide.py)."""
    page = get(app, "/help").text
    assert (
        "The verdicts are re-run at once, unless something changed that needs a full audit."
    ) in _plain(_fold(page, "q-confirm"))
    assert "once the verdicts are re-run or a full audit has run" in _plain(_fold(page, "q-change"))
    words = {w.name: w.means for g in help_words.GROUPS for w in g.words}
    assert words["Accept"].endswith("from the next re-run of the verdicts or full audit.")
    assert words["Re-run verdicts"].endswith(
        "It is not enough after a change that needs a full audit."
    )


def test_two_tier_sentences_are_helps_own_and_the_rest_are_the_reports():
    """The report's legend keeps its own words for inferred and ai_reviewed."""
    here = {w.name: w.means for w in help_words.TIERS.words}
    printed = dict(TIER_WORDS)
    assert {tier for tier in printed if here[tier] != printed[tier]} == {"inferred", "ai_reviewed"}
    assert here["inferred"] == (
        "A reading, not a fact in the file: an AI model's label, or a link that code proposes "
        "from a name."
    )
    assert here["ai_reviewed"] == "Accepted by the AI reviewer. It never counts as confirmed."


def test_every_page_under_more_has_its_line_and_the_menus_name(app):
    pages = {href: name for g in TAB_GROUPS for href, name in g if href not in PRIMARY_TABS}
    assert set(help_pages.MORE) == set(pages)
    fold = _fold(get(app, "/help").text, "q-pages")
    for href, name in pages.items():
        assert f"<dt><a href='{href}'>{name}</a></dt>" in fold


def test_the_answer_on_export_formats_names_the_ones_the_code_was_tested_with(app, monkeypatch):
    fold = html.unescape(_fold(get(app, "/help").text, "q-untested"))
    assert "So far one is tested: Cellebrite UFDR, report version 7.48." in fold
    more = set(tested.TESTED) | {(sorted(tested.TESTED)[0][0], "9.99")}
    monkeypatch.setattr(tested, "TESTED", more)
    fold = html.unescape(_fold(get(app, "/help").text, "q-untested"))
    assert "So far 2 are tested: Cellebrite UFDR, report version 7.48; " in fold


# ---------------------------------------------------------------- a problem, and what is private


def test_a_withheld_report_says_so_offers_no_file_and_keeps_the_way_to_reach_us(app, monkeypatch):
    def withhold() -> str:
        raise bug_report.NotClean("it held a file hash")

    monkeypatch.setattr(app, "_bug_report", withhold)
    page = get(app, "/help").text
    problem = page.split("id='bug-report'>", 1)[1].split("</section>", 1)[0]
    assert "<div class='k-note err'>" in problem
    words = html.unescape(re.sub(r"<[^>]+>", "", problem))
    assert "The bug report was withheld: it held a file hash. Nothing was saved." in words
    assert "without sending case content" in words and "Never send case content" in words
    assert "/help/bug-report.json" not in page and "Attach" not in words
    assert problem.count("id='support'") == 1 and "mailto:" in problem
    r = get(app, "/help/bug-report.json")
    assert r.status == 500 and "Nothing was saved" in r.text


def test_after_find_the_file_saved_is_still_the_text_help_showed(app):
    """Find and the words page show no report, so they do not change which one is saved."""
    page = get(app, "/help").text
    shown = html.unescape(re.search(r"<pre class='hlp-file'[^>]*>(.*?)</pre>", page, re.S)[1])
    get(app, "/help", q="absence")
    get(app, "/help", words="1")
    assert get(app, "/help/bug-report.json").text == shown


@pytest.mark.parametrize("what", ["name", "expert"])
def test_a_name_that_holds_a_word_mabillon_never_says_still_opens_help(tmp_path, what):
    app = App(home=tmp_path / "cases", port=PORT, expert="Dana Leader", model_check=None)
    post(app, "/case/new", name="The deleted messages of the gang leader")
    for query in ({}, {"q": "absence"}, {"words": "1"}):
        r = get(app, "/help", **query)
        assert r.status == 200, r.text[:300]
        assert "The deleted messages of the gang leader" in html.unescape(r.text)


# ---------------------------------------------------------------- a case that cannot be read


def _nothing_about_the_case(page: str) -> None:
    assert _state(page) == ("", "", "")
    assert _steps(page) == [("", "")] * 9
    assert "audit log holds" not in _words(page) and "id='flags'" not in page
    assert "The nine steps of a case" in page and "id='bug-report'" in page


def test_a_log_changed_outside_mabillon_leaves_help_open_without_the_case(app):
    conn = connect(app.case.db)
    tamper(conn, 2)
    conn.close()
    r = get(app, "/help")
    assert r.status == 200
    _nothing_about_the_case(r.text)
    assert get(app, "/help", q="absence").status == 200
    assert get(app, "/help", words="1").status == 200


@pytest.mark.parametrize("error", [CaseLocked, sqlite3.OperationalError])
def test_a_case_that_is_locked_or_busy_leaves_help_open_without_it(app, monkeypatch, error):
    def refuse(*_a: object, **_k: object) -> None:
        raise error("the case cannot be read now")

    monkeypatch.setattr("ui.app.connect_existing", refuse)
    monkeypatch.setattr(app, "_bug_report", lambda: "{}")
    r = get(app, "/help")
    assert r.status == 200
    _nothing_about_the_case(r.text)


def test_a_case_whose_file_is_gone_is_not_made_anew(app, db):
    db.unlink()
    r = get(app, "/help")
    assert r.status in (200, 303) and not db.exists()


# ---------------------------------------------------------------- its look


def test_help_draws_no_box_of_its_own_outside_its_page():
    """Every rule names Help's own page, so no other page changes with it."""
    rules = re.findall(r"(?m)^\s*([^@{}/*\n][^{}/*]*)\{", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S))
    assert rules and all("pg-help" in rule for rule in rules)


def test_the_page_keeps_its_headings_in_order(app):
    for query in ({}, {"q": "unproven"}, {"words": "1"}):
        main = get(app, "/help", **query).text.split("<main", 1)[1]
        levels = [int(n) for n in re.findall(r"<h([1-6])", main)]
        assert levels[0] == 1 and levels.count(1) == 1
        assert all(b - a <= 1 for a, b in zip(levels, levels[1:], strict=False))


def test_a_page_of_help_needs_no_case_to_be_drawn():
    page = Page("t", ME, None)
    assert "The nine steps of a case" in help_pages.help_page(page, "{}", None, False)

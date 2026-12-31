"""People and accounts (/identities): one question at a time, answered by the expert alone.

Nothing may tie an account to a person but the expert's own answer, so these tests hold the forms
to it: no answer is filled in, none is assumed, and a refused one keeps what was typed. They also
hold the counts the page prints against the records, and the page in each state a case can be in:
no files, no claims, a phone nobody has named the user of, no name given, an audit running, two
people of one name, sixty accounts, and names that hold words the app itself never says."""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from core import pipeline
from core.audit.invariants import check_report_text
from core.casework import cases
from core.casework.jobs import Job
from core.contracts import ClaimType, IdentityLinkStatus
from core.db import connect
from core.enrich.records import TEXTS_APART
from core.identity import links as L
from core.identity import set_aside
from core.ingest.account_codes import encoder
from core.report.html import TWO_TEXTS, render_report
from core.review import actions, activity, audit_log
from core.review.actions import ReviewError
from core.review.redecide import redecide
from core.review.status import claim_states
from eval import demo
from eval import first_case_standin as standin
from tests.test_quote_pages import import_lists
from ui import identity_pages
from ui.app import App, Request
from ui.css.identities import CSS
from ui.identity_facts import Facts

PORT = 8765
HOST = {"host": f"127.0.0.1:{PORT}"}
EXPERT = "expert:Pat Examiner"
SOKOLOV, ADDED = "ALEXANDER SOKOLOV", "person:alexander-sokolov"
PETROV, REYES = "person:dev:item1:owner", "person:dev:item2:owner"
TELEGRAM, ALEX = "acct:item1:Telegram:5551234", "acct:item1:SMS:+12125550182"
FIRST, SECOND = f"link:{TELEGRAM}|{ADDED}", f"link:{ALEX}|{ADDED}"


@pytest.fixture(scope="module")
def demo_root(tmp_path_factory) -> Path:
    """The demo case: both phones' users named, one name to place, and an audit behind it."""
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    return root


@pytest.fixture
def app(demo_root: Path, tmp_path: Path) -> App:
    """The app on a copy of the demo case, which a test may change."""
    root = tmp_path / "copy"
    shutil.copytree(demo_root, root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    a = App(home=demo.cases_dir(root), expert="Pat Examiner", port=PORT, model_check=None)
    a.open_case(case)
    return a


@pytest.fixture
def conn(app: App):  # noqa: ANN201
    db = connect(app.case.db)
    yield db
    db.close()


def get(app: App, **query: str) -> str:
    """The page without its styles, as an address opens it after the message about the last form
    is gone. Every page drawn here must pass the word check."""
    app.flash = None
    return _drawn(app, **query)


def _drawn(app: App, **query: str) -> str:
    r = app.handle(Request("GET", "/identities", query, dict(HOST)))
    assert r.status == 200
    check_report_text(r.text)
    return re.sub(r"<style>.*?</style>", "", r.text, flags=re.S)


def post(app: App, path: str, **form: str):  # noqa: ANN201
    form.setdefault("token", app.token)
    return app.handle(Request("POST", path, {}, dict(HOST), form))


def refused(app: App) -> str:
    message, error = app.flash
    assert error, message
    return message


def add_sokolov(conn: sqlite3.Connection) -> str:
    pid = actions.add_person(conn, SOKOLOV, EXPERT)
    L.propose_links(conn)
    return pid


def status(conn: sqlite3.Connection) -> dict[str, str]:
    return dict(conn.execute("SELECT id, status FROM identity_links"))


def answer(page: str) -> str:
    """The answer beside the open question."""
    return page.split("<section class='ids-ans'", 1)[1].split("</section>", 1)[0]


def state(page: str) -> str:
    """What waits for the expert, or what comes next: the lines under the title."""
    head = page.split("<div class='pg-identities'>", 1)[1]
    return words(head.split("<div class='ids-work'>")[0].split("<h2")[0])


def words(part: str) -> str:
    """A part of the page as it reads: a tag inside a sentence leaves no space behind."""
    part = part.replace("</b><span>", "</b> <span>")
    part = re.sub(r"</?(?:a|b|span|strong)\b[^>]*>", "", part)
    return html.unescape(" ".join(re.sub(r"<[^>]+>", " ", part).split()))


def people(page: str) -> str:
    return page.split("id='people'", 1)[1].split("id='others'", 1)[0]


# ---------------------------------------------------------------- only the expert's own answer


def test_a_link_on_calls_shown_only_by_a_name_says_what_it_covers(app, conn):
    ids = [f"acct:item1:WhatsApp:name:row:Calls!{n}:Alex Q" for n in range(3)]
    with conn:
        for n, aid in enumerate(ids):
            conn.execute(
                "INSERT INTO accounts VALUES (?, 'item1', 'x', NULL, 'WhatsApp', 'Alex Q',"
                " 'Alex Q')",
                (aid,),
            )
            conn.execute(
                "INSERT INTO calls (id, source_id, locator, app, from_account_id, direction,"
                " ts_utc) VALUES (?, 'item1', 'x', 'WhatsApp', ?, 'incoming', ?)",
                (f"call:q{n}", aid, f"2026-03-1{n}T12:00:00Z"),
            )
    (file,) = conn.execute("SELECT file_name FROM sources WHERE id = 'item1'").fetchone()
    said = f'overs all 3 calls that WhatsApp in {file} shows only as "Alex Q".'
    page = html.unescape(answer(get(app, account=ids[0], person=REYES)))
    assert f"This c{said}" in page  # beside the answers, before one is given
    assert "overs all" not in answer(get(app, account=TELEGRAM, person=REYES))
    post(app, "/identity/link", account=ids[0], person=REYES, use="yes", note="Reyes says so.")
    assert f"It c{said}" in html.unescape(render_report(conn))
    # every table and heading that prints the account says it is known by a name only
    whole = html.unescape(re.sub(r"<[^>]+>", "", get(app, account=ids[0], person=REYES)))
    printed = re.findall(r"WhatsApp [\"“]?Alex Q[\"”]?(.{0,22})", whole, re.S)
    assert len(printed) >= 2
    assert {x for x in printed if not x.startswith(" (shown by name only)")} == set(), printed


def test_no_answer_is_filled_in_on_any_question(app, conn):
    add_sokolov(conn)
    actions.add_claim(conn, "C99", *_paragraph(conn), ClaimType.COMMUNICATION, EXPERT)
    asked = [
        get(app, name="SUBJECT-1"),
        get(app, link=FIRST),
        get(app, account="acct:item1:Instagram:dp_garage", person=REYES),
    ]
    for page, choices in zip(asked, (3, 3, 2), strict=True):
        form = answer(page)
        radios = re.findall(r"<input type='radio'[^>]*>", form)
        assert len(radios) == choices and all(" required" in r for r in radios)
        assert " checked" not in form
        assert not re.search(r"<option value='[^']+' selected", form)  # nor a person picked
        assert "<textarea" in form or "name='note'" not in form  # Enter there is a new line


def test_the_browser_may_not_fill_in_an_answer_either(app, conn):
    """Back draws the question that is open now, and a browser puts into its fields what was in
    them before: the last account's yes and its reason, under the next account's name."""
    add_sokolov(conn)
    for query in ({}, {"name": "SUBJECT-1"}, {"account": TELEGRAM, "person": REYES}):
        page = get(app, **query)
        forms = re.findall(r'<form method="post" action="/(?:person|identity)/.*?</form>', page)
        kinds = r"<(?:textarea|select|input type='(?:radio|text)')[^>]*>"
        fields = [x for form in forms for x in re.findall(kinds, form)]
        assert "radio" in "".join(fields) and all(" autocomplete='off'" in x for x in fields)


def _paragraph(conn: sqlite3.Connection) -> tuple[str, str]:
    (para,) = conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY id LIMIT 1").fetchone()
    return para, "On March 12, 2026, SUBJECT-1 wrote to @northstar on Telegram."


@pytest.mark.parametrize("chosen", [{}, {"status": ""}, {"status": "proposed"}, {"status": "yes"}])
def test_an_answer_nobody_chose_is_refused_for_a_proposed_link(app, conn, chosen):
    add_sokolov(conn)
    before = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()
    post(app, "/identity/decide", id=FIRST, note="A reason, and no answer.", **chosen)
    assert refused(app) == "Not recorded: choose an answer"
    assert status(conn)[FIRST] == "proposed"
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone() == before


@pytest.mark.parametrize("chosen", [{}, {"use": ""}, {"use": "maybe"}])
def test_an_account_picked_by_hand_is_not_linked_without_a_yes(app, conn, chosen):
    account = "acct:item1:Telegram:5551234"
    post(app, "/identity/link", account=account, person=REYES, note="A reason.", **chosen)
    assert refused(app) == "Not recorded: choose an answer" and status(conn) == {}
    # the pick lists only open the question: they are read, and send nothing
    page = get(app)
    pick = page.split("id='others'", 1)[1].split("</form>", 1)[0]
    assert "<form method='get' action='/identities'" in pick and "Show the records" in pick
    # a no records nothing, and says so
    post(app, "/identity/link", account=account, person=REYES, use="no", note="")
    assert app.flash == ("Nothing recorded for Telegram 5551234.", False) and status(conn) == {}
    # a yes needs its reason, and then it is the expert's own decision
    post(app, "/identity/link", account=account, person=REYES, use="yes", note=" ")
    assert "say why, in one sentence" in refused(app) and status(conn) == {}
    post(app, "/identity/link", account=account, person=REYES, use="yes", note="He says so.")
    assert app.flash == ("Recorded for Telegram 5551234: confirmed.", False)
    assert status(conn) == {f"link:{account}|{REYES}": "confirmed"}


def test_a_name_with_no_answer_adds_nobody(app, conn):
    before = conn.execute("SELECT id FROM persons ORDER BY id").fetchall()
    for chosen in ({}, {"who": ""}, {"who": "yes"}):
        post(app, "/person/add", name=SOKOLOV, **chosen)
        assert refused(app) == "Not recorded: choose an answer"
    post(app, "/person/add", name=SOKOLOV, who="other")
    assert refused(app) == "Not recorded: choose who it is"
    assert conn.execute("SELECT id FROM persons ORDER BY id").fetchall() == before
    # the form for a name the page did not find records nothing either: it asks who it is
    page = get(app)
    form = page.split("Is a name in the document missing here?", 1)[0].rsplit("<form", 1)[1]
    assert "method='get'" in form
    assert "Who is VIKTOR ORLOV?" in words(get(app, name="VIKTOR ORLOV"))
    assert conn.execute("SELECT id FROM persons ORDER BY id").fetchall() == before


# ---------------------------------------------------------------- one question at a time


def test_the_next_question_opens_by_itself_and_the_last_answer_can_be_changed(app, conn):
    page = get(app)
    assert state(page).endswith("1 name to place") and "Go to Run the audit" not in page
    post(app, "/person/add", name=SOKOLOV, who="new")
    assert app.flash == ("Added ALEXANDER SOKOLOV. 2 accounts carry a part of the name.", False)
    # the account the document itself ties to the person is asked about first
    page = get(app)
    assert "2 accounts to decide for ALEXANDER SOKOLOV" in state(page)
    assert "Account 1 of 2" in page and f"value='{FIRST}'" in answer(page)
    assert "so answer both accounts before you run one" in answer(page)
    post(app, "/identity/decide", id=FIRST, status="unresolved", note="Only a short form.")
    assert app.flash == ("Recorded for Telegram 5551234: cannot tell yet.", False)
    message = _drawn(app).split('<div class="flash toast"', 1)[1].split("</div>", 1)[0]
    assert '<a href="/identities?link=link%3Aacct%3Aitem1%3ATelegram%3A5551234' in message
    page = get(app)
    assert "1 account to decide" in state(page)
    # the account keeps its place in the count, and the way back to the first one
    assert "Account 2 of 2" in page and f"value='{SECOND}'" in answer(page)
    assert "aria-label='Previous account: Telegram 5551234'" in page
    post(app, "/identity/decide", id=SECOND, status="rejected", note="He signs as Turner.")
    page = get(app)
    assert "Every question here is answered" in state(page) and "ids-ans" not in page
    # each answer stands on its account, with who gave it and why
    row = people(page).split("Telegram", 1)[1]
    assert "Cannot tell yet." in row and '"<span class="said">Only a short form.</span>"' in row
    assert row.index(">Answer it</a>") < row.index(">Change</a>")
    # the way back opens the same question, with where it stands and nothing chosen
    again = get(app, link=SECOND)
    assert "Rejected." in again and "Mabillon's code proposed this link" in again
    assert " checked" not in answer(again) and "Every question here is answered" in state(again)
    assert "Go to Run the audit" not in state(again)  # the open question comes first


def test_every_way_to_a_question_opens_that_question(app, conn):
    """An account's identifier can hold a "+", an "&" or an "@", and an address has to carry it."""
    odd = "+1 555&link=x@s.whatsapp.net"
    with conn:
        conn.execute(
            "INSERT INTO accounts VALUES (?, 'item1', 'Chats!2', NULL, 'WhatsApp', ?, 'Alex 2')",
            (f"acct:item1:WhatsApp:{odd}", odd),
        )
    add_sokolov(conn)
    third = f"link:acct:item1:WhatsApp:{odd}|{ADDED}"
    seen = set()
    for page in (get(app), get(app, link=SECOND), get(app, account=TELEGRAM, person=REYES)):
        for href in re.findall(r"<a [^>]*href='(/identities\?[^']+)'", page):
            asked = {k: v for k, (v,) in parse_qs(urlsplit(html.unescape(href)).query).items()}
            held = dict(
                re.findall(r"type='hidden' name='(\w+)' value='([^']*)'", answer(get(app, **asked)))
            )
            assert html.unescape(held["id"]) == asked["link"]
            seen.add(asked["link"])
    assert seen == {FIRST, SECOND, third}


def test_a_refused_answer_opens_its_question_again_with_what_was_typed(app, conn):
    add_sokolov(conn)
    r = post(app, "/identity/decide", id=SECOND, status="confirmed", note="  ", next="/identities")
    assert r.header("Location") == "/identities#answer"
    form = answer(get(app))
    assert f"value='{SECOND}'" in form  # the one that was refused, not the first one waiting
    assert "value='confirmed' required checked" in form and "Say why, in one sentence." in form
    assert " checked" not in answer(get(app))  # shown once
    # by hand: the choice, the reason and the pair
    typed = "Because <b>he</b> says so"
    post(app, "/identity/link", account=TELEGRAM, person=REYES, note=typed)
    page = get(app)
    assert f">{typed.replace('<', '&lt;').replace('>', '&gt;')}</textarea>" in answer(page)
    assert "Choose an answer." in answer(page) and "Marcus Reyes" in page.split("id='q1'")[1][:80]
    # who a name is
    post(app, "/person/add", name="SUBJECT-1", who="other")
    form = answer(get(app))
    assert "value='other' id='w2' required checked" in form and "Choose who it is." in form
    # the other names of a person: under that person, which is where the form stands
    r = post(app, "/person/aliases", id=PETROV, aliases="REYES", next=f"/identities#{PETROV}")
    assert r.header("Location") == f"/identities#{PETROV}"
    assert "(person:" not in refused(app)  # no record id in the sentence
    mine = people(get(app)).split(f"id='{PETROV}'", 1)[1].split("</tbody>", 1)[0]
    assert "<details class='ids-more' open>" in mine and "value='REYES'" in mine
    assert "Marcus Reyes" in mine and "class='k-err'" in mine


def test_what_was_typed_waits_while_nothing_can_be_recorded(app, conn):
    """A page left open in another tab can still send an answer. It is refused, and kept until
    there is a name to record it with; it is never shown in another case."""
    add_sokolov(conn)
    app.expert = None
    post(app, "/identity/decide", id=SECOND, status="rejected", note="He signs as Turner.")
    assert app.flash[1] and status(conn)[SECOND] == "proposed"
    assert "He signs as Turner." not in get(app)  # no form is open to hold it
    app.expert = "Pat Examiner"
    assert ">He signs as Turner.</textarea>" in answer(get(app))
    app.expert = None
    post(app, "/identity/decide", id=SECOND, status="rejected", note="He signs as Turner.")
    app.expert = "Pat Examiner"
    app._people_draft["case"] = "/another/case.db"
    page = get(app)
    assert "He signs as Turner." not in page and f"value='{FIRST}'" in answer(page)


def test_a_question_that_is_gone_says_so_and_the_next_one_opens(app):
    page = get(app, link=FIRST)
    assert "The question this address led to is no longer on this page" in page
    assert f'Who is <span class="q">{SOKOLOV}</span>?' in page
    page = get(app, account="acct:none", person=PETROV)
    assert "That account or that person is no longer in this case." in page


@pytest.mark.parametrize(
    ("path", "form", "why"),
    [
        ("/person/remove", {"id": "person:gone"}, "that person is no longer on this page"),
        (
            "/identity/link",
            {"account": "acct:gone", "person": PETROV, "use": "yes", "note": "x"},
            "that account is no longer in this case",
        ),
        (
            "/identity/decide",
            {"id": FIRST, "status": "rejected", "note": "x"},
            "that account is no longer proposed for the person",
        ),
    ],
)
def test_a_refusal_names_no_record_id(app, path, form, why):
    post(app, path, **form)
    assert refused(app) == f"Not recorded: {why}"


# ---------------------------------------------------------------- who a name is


def test_a_name_set_aside_is_asked_about_no_more_until_it_is_taken_back(app, conn):
    before = conn.execute("SELECT id FROM persons ORDER BY id").fetchall()
    post(app, "/person/add", name=SOKOLOV, who="none")
    assert app.flash == ("Set aside: ALEXANDER SOKOLOV is not a person.", False)
    page = get(app)
    assert "Nothing to decide here" in state(page) and "Who is " not in page
    assert "Set aside, and asked about no more:" in page and "(not a person)" in page
    # it adds nobody and ties nothing, so no verdict waits for a new audit
    assert conn.execute("SELECT id FROM persons ORDER BY id").fetchall() == before
    assert "not in the verdicts yet" not in page and "used every answer" not in page
    (actor, payload) = conn.execute(
        "SELECT actor, payload_json FROM audit_log WHERE action = 'name.set_aside'"
    ).fetchone()
    assert (actor, json.loads(payload)) == (EXPERT, {"name": SOKOLOV, "why": "not a person"})
    # the name leads back to its question, which says who set it aside and offers the way back
    page = get(app, name=SOKOLOV)
    assert "Set aside as not a person, by Pat Examiner, " in words(page)
    back = "Mabillon asks who it is again. No verdict changes."
    assert "Not decided yet" in answer(page) and back in answer(page)
    post(app, "/person/add", name=SOKOLOV, who="back")
    assert app.flash == ("ALEXANDER SOKOLOV is a name to place again.", False)
    assert f'Who is <span class="q">{SOKOLOV}</span>?' in get(app)
    # a name given to a person is that person's, whatever was said of it before
    post(app, "/person/add", name=SOKOLOV, who="none")
    post(app, "/person/add", name=SOKOLOV, who="new")
    page = get(app)
    assert "Set aside, and asked about no more" not in page and "Did " in page


def test_a_name_set_aside_moves_no_verdict_count_or_check(app, conn):
    """Not in the case as it stands, and not in an audit made while the name is set aside. Taken
    back, the case is as it was and the log holds two entries more, with its chain whole."""

    def stored() -> dict[str, list]:
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        return {
            t: conn.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()  # noqa: S608
            for (t,) in tables
            if t != "audit_log"
        }

    def found() -> list[tuple]:
        """What an audit made of each claim, without the ids and times of that audit."""
        return [
            (
                s.claim.id,
                s.decision.model_dump(exclude={"id", "pipeline_run_id", "decided_at_utc"}),
                s.assumptions,
                s.checks,
                [x.model_dump(exclude={"model_run_id"}) for x in s.evidence],
            )
            for s in claim_states(conn)
        ]

    def log() -> list[tuple]:
        return conn.execute("SELECT * FROM audit_log ORDER BY seq").fetchall()

    pipeline.run_audit(conn, standin.components_for(conn, False))
    rows, states, before, entries = stored(), claim_states(conn), found(), log()
    set_aside.set_aside(conn, SOKOLOV, set_aside.NOBODY, EXPERT)
    assert stored() == rows and claim_states(conn) == states
    pipeline.run_audit(conn, standin.components_for(conn, False))
    assert found() == before and len(before) == len(states) > 20
    rows, states = stored(), claim_states(conn)
    set_aside.take_back(conn, SOKOLOV, EXPERT)
    assert stored() == rows and claim_states(conn) == states
    assert log()[: len(entries)] == entries and audit_log.verify_chain(conn)
    said = "SELECT count(*) FROM audit_log WHERE action IN ('name.set_aside', 'name.take_back')"
    assert conn.execute(said).fetchone() == (2,)


def test_a_name_that_would_match_somebody_here_cannot_be_added(app, conn):
    page = get(app, name="VIKTOR PETROV")
    assert "It has the same surname as Daniel Petrov." in words(page)
    form = answer(page)
    assert "A person not listed here yet" not in form and "Someone else" in form
    assert form.count("Set aside, and no verdict changes.") == 2  # and "Not a person"
    # nor by a form that asks for it all the same: the refusal stands beside what was typed
    post(app, "/person/add", name="VIKTOR PETROV", who="new")
    assert "would also match Daniel Petrov (under People)" in refused(app)
    assert "would also match" in answer(get(app))
    post(app, "/person/add", name="VIKTOR PETROV", who="alike")
    aside = "Set aside: VIKTOR PETROV is someone else the audit could not tell apart."
    assert app.flash == (aside, False)
    assert set_aside.names(conn)["viktor petrov"].why == set_aside.ALIKE
    assert status(conn) == {}


def test_a_name_is_another_name_for_somebody_here_and_it_is_said_where_it_stands(app, conn):
    actions.add_claim(conn, "C99", *_paragraph(conn), ClaimType.COMMUNICATION, EXPERT)
    page = get(app)
    assert "2 names to place" in state(page)
    post(app, "/person/add", name="SUBJECT-1", who="other", same_as=PETROV)
    assert app.flash[0].startswith("SUBJECT-1 is another name for Daniel Petrov.")
    mine = people(get(app)).split(f"id='{PETROV}'", 1)[1].split("</th>", 1)[0]
    assert "Also called SUBJECT-1." in words(mine) and ">C99</a>" in mine
    page = get(app, name="SUBJECT-1")  # and nothing is asked about it again
    assert "The audit reads this name as Daniel Petrov already." in words(page)
    assert "<input type='radio'" not in answer(page)


def test_the_accounts_that_carry_a_name_are_shown_before_it_is_added(app):
    page = get(app)
    carry = page.split("2 accounts on the phones carry a part of this name", 1)[1]
    rows = [words(x) for x in re.findall(r"<li>(.*?)</li>", carry.split("</ul>", 1)[0])]
    assert rows == [
        'Telegram 5551234 Account name "@alex92". 21 messages in item1.xlsx, 8 in item2.xlsx.',
        'SMS +12125550182 Account name and saved contact "Alex". 10 messages in item1.xlsx.',
    ]
    assert "Mabillon then asks about the 2 accounts, one at a time." in answer(page)
    page = get(app, name="VIKTOR ORLOV")
    assert "No account on the phones carries a part of this name" in page
    assert "Added with no account." in answer(page) and "then asks" not in answer(page)


def test_a_name_given_to_a_phone_an_account_or_an_event_is_not_asked_about(conn):
    para, _ = _paragraph(conn)
    text = "On March 12, 2026, TARGET PHONE messaged BLUE LINE after KINGS SEARCH."
    actions.add_claim(conn, "C99", para, text, ClaimType.COMMUNICATION, EXPERT)

    def asked() -> set[str]:
        return {u.name for u in L.unplaced_names(conn, L.load(conn).persons)}

    assert {"TARGET PHONE", "BLUE LINE", "KINGS SEARCH"} <= asked()
    actions.name_device(conn, "dev:item1", ["the TARGET PHONE"], EXPERT)
    assert "TARGET PHONE" not in asked() and "BLUE LINE" in asked()
    actions.name_account(conn, "+1 (212) 555-0182", ["BLUE LINE"], EXPERT)
    assert "BLUE LINE" not in asked() and "KINGS SEARCH" in asked()
    with conn:
        conn.execute(
            "INSERT INTO case_events VALUES ('the KINGS SEARCH', '2026-03-12', '2026-03-12', ?,"
            " 'the search', ?, '2026-10-30T23:30:00Z')",
            (para, EXPERT),
        )
    assert "KINGS SEARCH" not in asked() and SOKOLOV in asked()


def test_only_an_expert_sets_a_name_aside_and_only_one_that_can_be(conn):
    for name, why, words_ in [
        ("", set_aside.NOBODY, "enter the name as the document writes it"),
        ("X" * 200, set_aside.NOBODY, "enter the name as the document writes it"),
        ("TARGET PHONE", "because", "say whether the name is not a person"),
        ("PETROV", set_aside.NOBODY, "PETROV is a person on this page already"),
    ]:
        with pytest.raises(ReviewError, match=words_):
            set_aside.set_aside(conn, name, why, EXPERT)
    with pytest.raises(ReviewError):
        set_aside.set_aside(conn, "TARGET PHONE", set_aside.NOBODY, "system")
    with pytest.raises(ReviewError, match="TARGET PHONE is not set aside"):
        set_aside.take_back(conn, "TARGET PHONE", EXPERT)
    assert set_aside.names(conn) == {}


def test_what_a_new_person_would_also_match_is_named_with_the_refusal(conn):
    assert actions.person_clash(conn, SOKOLOV) is None
    who, why = actions.person_clash(conn, "Viktor Petrov")
    assert who == "Daniel Petrov" and "could not tell them apart" in why
    with pytest.raises(ReviewError) as told:
        actions.add_person(conn, "Viktor Petrov", EXPERT)
    assert str(told.value) == why  # the page and the refusal say the same
    actions.set_aliases(conn, PETROV, ["HAL"], EXPERT)
    who, why = actions.person_clash(conn, "HAL")
    assert who == "Daniel Petrov" and "whom the document also calls HAL" in why


# ---------------------------------------------------------------- the records for and against


def test_the_records_against_a_link_are_worded_and_drawn_like_those_for_it(app, conn):
    add_sokolov(conn)
    page = get(app, link=FIRST)
    both = page.split("<div class='ids-two'>", 1)[1].split("<div class='k-read ids-foot'>", 1)[0]
    for_, against = both.split("<h3>Against, or pointing elsewhere</h3>")
    assert for_.count("<ul class='ids-sig'>") == against.count("<ul class='ids-sig'>") == 1
    # one name from both files is one record with both places, and nothing is dropped
    assert "The account name in both files. Its" in words(for_)
    assert "item1.xlsx, Chats sheet, row 938" in for_ and "item2.xlsx, Chats sheet" in for_
    assert "Sasha N" in against and "hey its sasha. marc gave me ur name" in against
    assert "Sent by 5551234, Feb 20, 2026, 7:02:11 PM EST (America/New_York)" in against
    # what the match does not show stands beside it, in view
    assert "Only a short form of the first name matches." in for_ and "<details" not in both
    assert "No name on this account holds SOKOLOV." in words(for_)
    # every record's id is on the page, in one fold
    held = page.split("<summary>Record ids</summary>", 1)[1].split("</details>", 1)[0]
    case = L.load(conn)
    person = next(p for p in case.persons if p.id == ADDED)
    cand = next(c for c in L.candidates(case, person) if TELEGRAM in c.group.account_ids)
    for s in [*cand.support, *cand.against]:
        assert s.record_id in held, s
    assert FIRST in held


def test_a_pair_no_record_names_says_so_and_still_shows_what_speaks_against_it(app, conn):
    own = "acct:item1:Instagram:dp_garage"
    page = get(app, account=own, person=REYES)
    assert "You picked this account and this person together." in page
    assert "Nothing ties them until you confirm it." in page
    assert "No record puts this person's name on this account." in page
    against = page.split("<h3>Against, or pointing elsewhere</h3>", 1)[1].split("</ul>", 1)[0]
    assert "This is an own account of the Apple iPhone 13" in words(against)
    assert "stipulated as the phone of Daniel Petrov." in words(against)
    assert "Instagram dp_garage" in words(page.split("id='q1'", 1)[1][:120])
    # an account of the person's own phone counts already: there is nothing to answer
    page = get(app, account=own, person=PETROV)
    assert "Nothing to answer" in answer(page) and "<input type='radio'" not in answer(page)
    case = L.load(conn)
    reyes = next(p for p in case.persons if p.id == REYES)
    group = next(g for g in case.groups.values() if own in g.account_ids)
    pair = L.pair(case, reyes, group)
    assert pair.level is None and not pair.support
    # whose phone it is an account of, and the names its user gives in messages
    assert {(s.kind, s.about) for s in pair.against} == {(L.OWNER, "dev:item1"), (L.INTRO, "")}
    assert L.candidate(case, reyes, group) is None  # and code never proposes it


def test_an_account_confirmed_for_somebody_says_so_before_it_is_given_to_another(app, conn):
    add_sokolov(conn)
    assert "already.</b>" not in get(app, account=TELEGRAM, person=REYES)
    link = IdentityLinkStatus.CONFIRMED
    actions.decide_identity_link(conn, FIRST, link, EXPERT, "He says so.")
    page = words(get(app, account=TELEGRAM, person=REYES))
    assert "This account is confirmed for ALEXANDER SOKOLOV already." in page
    assert "A yes here counts its messages and calls for both." in page
    actions.decide_identity_link(conn, FIRST, IdentityLinkStatus.REJECTED, EXPERT, "He does not.")
    assert "already.</b>" not in get(app, account=TELEGRAM, person=REYES)


def test_how_a_claim_writes_an_account():
    seen = [L.Seen("@northstar", "thread title", "a", "s", "l")]
    phone = L.AccountGroup(("tel", "+12125550182"), ["a"], "SMS", "+12125550182", [])
    telegram = L.AccountGroup(("telegram", "5551234"), ["b"], "Telegram", "5551234", [], seen)
    assert L.written_in(phone, 'saved as "Alex" at +1 (212) 555-0182.') == "+1 (212) 555-0182"
    assert L.written_in(phone, "at +1 (212) 555-0183 on Item 1") == ""
    assert L.written_in(telegram, "The user @NorthStar is ALEXANDER.") == "@NorthStar"
    assert L.written_in(telegram, "The user @northstar2 is ALEXANDER.") == ""  # another handle
    assert L.as_written("ALEXANDER SOKOLOV", "sokolov") == "SOKOLOV"
    # words that name nobody mark no message, and neither does a word too short to be a name
    seen.append(L.Seen("Al from the garage", "saved contact", "a", "s", "l"))
    person = L.Person("p", "ALEXANDER SOKOLOV", "", ("alexander", "sokolov"), ())
    marks = L.name_words(person, telegram)
    assert marks == {"alexander", "sokolov", "northstar", "garage"}


# ---------------------------------------------------------------- the conversations


def _talks(page: str) -> list[str]:
    return [x.split("</section>", 1)[0] for x in page.split("<section class='cv ids-cv")[1:]]


def test_a_conversation_is_drawn_whole_with_the_messages_that_use_a_name_in_view(app, conn):
    add_sokolov(conn)
    page = get(app, link=FIRST)
    context = "The conversations below are context: no message there is labeled for or against."
    assert context in words(page)  # code marks where a name is used, and takes no side
    talks = _talks(page)
    assert [re.search(r"(\d+) messages, ", words(t)).group(1) for t in talks] == ["21", "8"]
    for talk, sid in zip(talks, ("item1", "item2"), strict=True):
        drawn = re.findall(r"<dt>Record id</dt><dd>([^<]+)</dd>", talk)
        want = conn.execute(
            "SELECT id FROM messages WHERE thread_id = (SELECT thread_id FROM messages WHERE"
            " source_id = ? AND sender_account_id LIKE '%Telegram:5551234' LIMIT 1)"
            " ORDER BY ts_utc, id",
            (sid,),
        ).fetchall()
        assert [(x,) for x in drawn] == want  # every message once, in the order they were sent
        in_view = re.sub(r"<details class='cv-more.*?</ol></details>", "", talk, flags=re.S)
        assert in_view.count("s the name") == talk.count("s the name") > 0
        assert in_view.count("<li class='cv-m") < len(want)
        assert "<b>observed</b> Read straight from" in talk
    assert 'Gives the name "sasha"' in words(talks[0])
    assert 'Uses the name "sasha"' in words(talks[1])


def test_a_conversation_is_drawn_when_its_messages_write_their_sides_twice(app, conn):
    """No sender or receiver of such a message is stored: the import lists everyone it read on
    each, and that is how the conversation is one with the account."""
    add_sokolov(conn)
    (thread,) = conn.execute(
        "SELECT thread_id FROM messages WHERE sender_account_id = ? LIMIT 1", (TELEGRAM,)
    ).fetchone()
    ids = [i for (i,) in conn.execute("SELECT id FROM messages WHERE thread_id = ?", (thread,))]
    before = _talks(get(app, link=FIRST))
    with conn:
        conn.execute("UPDATE messages SET sender_account_id = NULL WHERE thread_id = ?", (thread,))
        conn.executemany("DELETE FROM message_recipients WHERE message_id = ?", [(i,) for i in ids])
        listed = dict.fromkeys(ids, encoder(conn, "item1")([TELEGRAM]))
        import_lists(conn, ids[0], {"records_with_sides_written_twice": listed})
    after = _talks(get(app, link=FIRST))
    assert len(before) == len(after) == 2
    assert "21 messages, " in words(after[0]) and words(after[0]).count("Unknown sender") == 21


def test_a_message_of_two_texts_says_which_was_sent_is_not_known(app, conn):
    """In the conversation and beside the record against the link, since the name may be in only
    one of the texts; a message with no name marked says nothing of quoted words."""
    add_sokolov(conn)
    given, other = "msg:item1:Chats!938", "msg:item1:Chats!939"
    with conn:
        conn.execute(
            "UPDATE messages SET body = body || ? WHERE id IN (?, ?)",
            (f"{TEXTS_APART}another text", given, other),
        )
    page = get(app, link=FIRST)
    rows = {
        words(x.split("<dt>Record id</dt>", 1)[1].split("</dd>", 1)[0]): words(x)
        for x in _talks(page)[0].split("<li class='cv-m")[1:]
    }
    assert 'Gives the name "sasha"' in rows[given] and TWO_TEXTS in rows[given]
    short = TWO_TEXTS.replace(", and the words quoted may be in only one of them", "")
    assert "the name" not in rows[other] and short in rows[other]
    assert sum("two different texts" in x for x in rows.values()) == 2
    against = page.split("<h3>Against, or pointing elsewhere</h3>", 1)[1].split("</ul>", 1)[0]
    (said,) = [x for x in against.split("<li>")[1:] if "another text" in x]
    assert f'gives the name "sasha". {TWO_TEXTS}' in words(said)


def test_a_long_conversation_says_how_much_of_it_is_not_drawn(app, conn):
    """And a message with no words, no time or no known sender is a row like any other."""
    add_sokolov(conn)
    (thread,) = conn.execute(
        "SELECT thread_id FROM messages WHERE sender_account_id = ? LIMIT 1", (TELEGRAM,)
    ).fetchone()
    more = [(None, None, ""), *((TELEGRAM, "2026-04-01T12:00:00Z", f"n {i}") for i in range(500))]
    with conn:
        conn.executemany(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
            " ts_utc, body) VALUES (?, 'item1', ?, ?, ?, 'incoming', ?, ?)",
            [
                (f"msg:item1:Chats!{n}", f"Chats!{n}", thread, *each)
                for n, each in enumerate(more, 9000)
            ],
        )
        conn.execute(
            "INSERT INTO attachments (id, source_id, locator, message_id, file_name) VALUES"
            " ('att:x', 'item1', 'Chats!9000', 'msg:item1:Chats!9000', 'IMG <1>.jpg')"
        )
    talk = _talks(get(app, link=FIRST))[0]
    text = words(talk)
    assert "522 messages" in text and talk.count("<li class='cv-m") < 230
    held = re.search(r"(\d+) later messages", text)
    left = re.search(r"([\d,]+) of them are not drawn here, the latest ones\.", text)
    assert int(held.group(1)) - 200 == int(left.group(1))
    first = talk.split("msg:item1:Chats!9000", 1)[0].rsplit("<li class='cv-m", 1)[1]
    assert "Unknown sender" in first and "No words in this message" in first
    assert "no time" in first and 'Attachment: <span class="q">IMG &lt;1&gt;.jpg</span>' in first
    assert "No usable time" in talk


# ---------------------------------------------------------------- the counts


def test_what_each_file_holds_of_an_account_is_what_its_records_add_up_to(app, conn):
    """Counted here record by record. A message to oneself is one message, and so is one that an
    account the file lists under two apps stands on both ends of."""
    a, b = ALEX, "acct:item1:Phone:+12125550182"
    with conn:
        conn.execute(
            "INSERT INTO accounts VALUES (?, 'item1', 'Calls!1', NULL, 'Phone', ?, NULL)",
            (b, "+12125550182"),
        )
        (mid,) = conn.execute(
            "SELECT id FROM messages WHERE sender_account_id = ? LIMIT 1", (a,)
        ).fetchone()
        conn.execute("INSERT INTO message_recipients VALUES (?, ?, NULL)", (mid, b))
        conn.execute(
            "INSERT INTO message_recipients SELECT MIN(id), sender_account_id, NULL FROM messages"
            " WHERE sender_account_id = ?",
            (TELEGRAM,),
        )
    f = Facts(conn)
    keys = {x: g.key for g in f.case.groups.values() for x in g.account_ids}
    assert keys[a] == keys[b]
    on: dict[str, set] = {}
    for m, sender in conn.execute("SELECT id, sender_account_id FROM messages"):
        on[m] = {keys[sender]} if sender in keys else set()
    for m, to in conn.execute("SELECT message_id, account_id FROM message_recipients"):
        on[m].add(keys[to])
    where = dict(conn.execute("SELECT id, source_id FROM messages"))
    messages = Counter((k, where[m]) for m, ks in on.items() for k in ks)
    calls = Counter(
        (k, sid)
        for sid, x, y in conn.execute("SELECT source_id, from_account_id, to_account_id FROM calls")
        for k in {keys[z] for z in (x, y) if z in keys}
    )
    assert f.amounts == {at: (messages[at], calls[at]) for at in messages.keys() | calls.keys()}
    # and the page prints them, for the phones' own accounts and for the ones tied to nobody
    page = get(app)
    for g in f.case.groups.values():
        got = [f.amounts.get((g.key, x.id), (0, 0)) for x in f.files]
        cells = [
            ", ".join(
                f"{n:,} {noun}{'' if n == 1 else 's'}"
                for n, noun in ((m, "message"), (c, "call"))
                if n
            )
            or "none"
            for m, c in got
        ]
        row = page.split(f'{g.app} <span class="q">{g.identifier}</span></th>', 1)[1]
        assert re.findall(r"</span>([^<]*)</td>", row.split("</tr>", 1)[0])[-2:] == cells, g.label


def test_a_record_counts_for_everyone_the_import_read_on_it(app, conn):
    """A call with several callees stores the first of them, and a record that writes its sides
    twice stores nobody: the import lists everyone it read on each, and the record counts once for
    each of them. An account a file lists with no such record is never said to have none there."""
    more, number = "acct:item1:Phone:+19995550123", "+19995550123"
    call, frm, to = conn.execute(
        "SELECT id, from_account_id, to_account_id FROM calls WHERE source_id = 'item1' AND"
        " from_account_id IS NOT NULL AND to_account_id IS NOT NULL ORDER BY id"
    ).fetchone()
    msg, sender = conn.execute(
        "SELECT id, sender_account_id FROM messages WHERE source_id = 'item1' AND"
        " sender_account_id = ? ORDER BY id",
        (TELEGRAM,),
    ).fetchone()
    with conn:
        conn.execute(
            "INSERT INTO accounts VALUES (?, 'item1', 'Calls!99', NULL, 'Phone', ?, NULL)",
            (more, number),
        )

    def held() -> list[str]:
        row = get(app).split(f'Phone <span class="q">{number}</span></th>', 1)[1]
        return re.findall(r"</span>([^<]*)</td>", row.split("</tr>", 1)[0])[-2:]

    def counted(*accounts: str) -> list[tuple[int, int]]:
        f = Facts(conn)
        return [f.amounts.get((f.group(a).key, "item1"), (0, 0)) for a in accounts]

    before = counted(frm, to, sender)
    assert held() == ["none read as from or to it", "none"]
    code = encoder(conn, "item1")
    with conn:
        sides = {"callers": code([frm]), "callees": code([to, more])}
        import_lists(conn, call, {"calls_naming_several_on_a_side": {call: sides}})
    assert held() == ["1 call", "none"] and counted(frm, to, sender) == before
    with conn:
        conn.execute(
            "UPDATE messages SET sender_account_id = NULL, direction = 'unknown' WHERE id = ?",
            (msg,),
        )
        listed = [*code([sender, more]), "someone who could not be read from it"]
        import_lists(conn, msg, {"records_with_sides_written_twice": {msg: listed}})
    assert held() == ["1 message, 1 call", "none"] and counted(frm, to, sender) == before


def test_an_account_that_carries_the_name_with_no_record_of_its_own_says_what_was_read(app, conn):
    """A record can name an account and not say, or write twice, which side it is on."""
    with conn:
        conn.execute(
            "INSERT INTO accounts VALUES ('acct:item1:Signal:x9', 'item1', 'Calls!99', NULL,"
            " 'Signal', 'x9', 'Alexander')"
        )
    page = words(get(app, name=SOKOLOV))
    assert (
        'Signal x9 Account name "Alexander". No message or call was read as from or to it.' in page
    )


def test_the_change_notice_counts_what_waits_and_stays_until_a_full_audit(app, conn):
    page = get(app)
    assert "Not current" not in words(page).split("People")[0].split("Your answer")[0]
    post(app, "/person/add", name=SOKOLOV, who="new")
    page = get(app)  # while a question is open the notice is one line above the page
    assert '<strong>The claims read "Not current" now.</strong>' in page
    assert "not in the verdicts yet" not in page
    post(app, "/identity/decide", id=FIRST, status="confirmed", note="He says so.")
    post(app, "/identity/decide", id=SECOND, status="rejected", note="He signs as Turner.")
    waits = "3 changes here are not in the verdicts yet: 1 person added, 2 accounts answered."
    page = words(get(app))
    assert waits in page and "They count from the next full audit." in page
    assert "Go to Run the audit" in page
    # re-running the verdicts would read no new name and no new link, so it is refused
    with pytest.raises(ReviewError, match="run the full audit"):
        redecide(conn, EXPERT)
    assert waits in words(get(app))
    pipeline.run_audit(conn, standin.components_for(conn, False))
    page = get(app)
    assert "not in the verdicts yet" not in page and "Go to Run the audit" not in state(page)
    assert "Every question here is answered" in state(page)
    assert re.search(r"The audit of \w+ \d+, \d{4} used every answer on this page\.", state(page))
    # one answer changed after it: one change, and no person is counted again
    post(app, "/identity/decide", id=SECOND, status="unresolved", note="")
    post(app, "/identity/decide", id=SECOND, status="rejected", note="He signs as Turner.")
    page = words(get(app))
    assert "1 change here is not in the verdicts yet: 1 account answered. It counts" in page


def test_a_person_added_and_taken_off_again_leaves_nothing_to_count(app, conn):
    post(app, "/person/add", name="VIKTOR ORLOV", who="new")
    assert app.flash[0] == "Added VIKTOR ORLOV. No account carries a part of the name."
    r = post(app, "/person/remove", id="person:viktor-orlov", next="/identities#people")
    assert app.flash[0].startswith("Person removed.") and r.status == 303
    post(app, "/person/add", name=SOKOLOV, who="none")
    page = words(get(app))
    # the claims do read "Not current": the audit looks at the log, not at what is left
    assert "What changed here is not in the verdicts yet." in page and "0 " not in state(get(app))


# ---------------------------------------------------------------- the states of a case


def test_an_empty_case_says_what_comes_first_and_asks_nothing(tmp_path):
    app = App(home=tmp_path / "cases", expert="Pat Examiner", port=PORT, model_check=None)
    post(app, "/case/new", name="First case")
    page = get(app)
    assert "Two things come first" in page and "Go to Set up and run" in page
    assert "ids-ans" not in page and "id='people'" not in page and "id='others'" not in page
    app.expert = None
    assert 'action="/expert"' in get(app)


def test_with_files_and_no_claims_or_users_the_page_says_what_is_missing(app, conn):
    for sid in ("item1", "item2"):
        actions.withdraw_stipulation(conn, f"stip:device_owner:dev:{sid}", EXPERT)
    with conn:
        conn.execute("UPDATE claims SET status = 'removed'")
    page = get(app)
    assert "No claims yet." in page and "First say who used each phone." in page
    waits = "2 phones have no user yet: the Apple iPhone 13 and the Samsung Galaxy S22."
    assert waits in words(page)
    assert "Go to Run the audit" not in state(page)
    # who the withdrawn stipulation was about stays on the page, and cannot be taken off here
    assert people(page).count("That is withdrawn on") == 2
    assert "Remove this person" not in people(page)
    with conn:
        conn.execute("DELETE FROM stipulations")
        conn.execute("DELETE FROM persons")
    page = get(app)
    assert "Nobody yet. Say who used each phone on" in page
    assert "An account is tied to a person, so place a name first." in page
    assert "name='account'" not in page


def test_with_no_name_given_the_question_shows_and_asks_for_the_name_first(app, conn):
    add_sokolov(conn)
    app.expert = None
    for query in ({}, {"name": "VIKTOR ORLOV"}, {"account": TELEGRAM, "person": REYES}):
        page = get(app, **query)
        assert "so enter it first." in answer(page) and 'action="/expert"' in answer(page)
        assert "<input type='radio'" not in page
        sends = set(re.findall(r'<form method="post" action="([^"]+)"', page))
        assert not {a for a in sends if a.startswith(("/person/", "/identity/"))}


def test_while_an_audit_runs_the_page_can_be_read_and_nothing_recorded(app, conn):
    add_sokolov(conn)
    app.jobs.current = Job("audit", app.case.db, done=5, total=23)
    page = get(app)
    assert "Answers open again when the audit ends." in answer(page)
    assert "2 accounts to decide" in state(page) and "<div class='ids-two'>" in page
    sends = set(re.findall(r'<form method="post" action="([^"]+)"', page))
    assert not {a for a in sends if a.startswith(("/person/", "/identity/"))}
    assert "A name that is missing here can be added when the audit ends." in page
    typed = "He signs as Turner."
    post(app, "/identity/decide", id=SECOND, status="rejected", note=typed)
    assert app.flash[1] and status(conn)[SECOND] == "proposed"
    assert typed not in get(app)
    app.jobs.current.end("done", "Finished.")
    assert f">{typed}</textarea>" in answer(get(app))  # it waited for the audit to end


def test_two_people_of_one_name_are_told_apart_and_the_claims_that_mean_either_are_named(app, conn):
    actions.stipulate_device_owner(conn, "dev:item2", "Daniel Petrov", EXPERT)
    page = get(app)
    first, second = "(the Apple iPhone 13's user)", "(the Samsung Galaxy S22's user)"
    assert first in words(people(page)) and second in words(people(page))
    said = words(page)
    assert f"PETROV fits Daniel Petrov {first} and Daniel Petrov {second}." in said
    assert "The audit cannot tell which one these" in said and "/claim?id=C05" in page
    # the pick lists tell them apart too
    assert f"Daniel Petrov {first}</option>" in page and f"Daniel Petrov {second}</option>" in page


def test_sixty_accounts_are_all_asked_about_and_twelve_of_them_drawn_in_view(app, conn):
    with conn:
        conn.executemany(
            "INSERT INTO accounts VALUES (?, 'item1', ?, NULL, 'Signal', ?, ?)",
            [
                (f"acct:item1:Signal:u{i}", f"Contacts!{900 + i}", f"u{i}", f"Alexander {i}")
                for i in range(60)
            ],
        )
    add_sokolov(conn)
    page = get(app)
    assert "62 accounts to decide" in state(page) and "Account 1 of 62" in page
    assert "so answer all 62 accounts before you run one" in answer(page)
    mine = people(page).split("Daniel Petrov")[0]
    assert mine.split("<details class='ids-rest'>")[0].count("Proposed, not confirmed.") == 12
    assert "50 more accounts" in mine and mine.count("Proposed, not confirmed.") == 62
    # the other accounts that carry the name are all there too, most of them a fold away
    assert re.search(r"<summary>6\d more records</summary>", page)
    assert page.count(">See its records</a>") == 61
    # and the question before the name is added shows eight of them, with a fold for the rest
    actions.remove_person(conn, ADDED, EXPERT)
    page = get(app, name=SOKOLOV)
    assert "62 accounts on the phones carry a part of this name" in page
    assert "54 more accounts" in page
    carry = page.split("carry a part of this name", 1)[1].split("</section>", 1)[0]
    assert carry.count("<li>") == 62 and carry.split("<details")[0].count("<li>") == 8


def test_an_account_with_no_name_says_none(app):
    page = get(app, account="acct:item1:Instagram:dp_garage", person=REYES)
    assert "Both files give it no name." in page
    row = people(page).split('Instagram <span class="q">dp_garage</span>', 1)[1]
    assert row.split("</td>", 1)[0].endswith("<td class='nm no'>none")


def test_names_and_files_keep_their_own_words_and_none_of_their_markup(app, conn):
    """A contact saved as "the leader", an account named "Deleted Account" and markup in a file
    name are the source's words. The app's own may hold none of them (every page drawn here
    passes the check)."""
    add_sokolov(conn)
    with conn:
        conn.execute("UPDATE accounts SET display_name = 'Alex the leader' WHERE id = ?", (ALEX,))
        conn.execute(
            "UPDATE accounts SET display_name = 'Deleted <i>Account</i>' WHERE id LIKE"
            " 'acct:item1:Instagram:%'"
        )
        conn.execute("UPDATE sources SET file_name = '<b>leader</b> 1.xlsx' WHERE id = 'item1'")
        conn.execute("UPDATE devices SET label = 'Deleted & \"co\" (X1)' WHERE id = 'dev:item1'")
        conn.execute(
            "UPDATE messages SET body = 'its alex, the leader <script>x</script>' WHERE id ="
            " 'msg:item1:Chats!666'"
        )
    for query in ({}, {"link": SECOND}, {"account": ALEX, "person": REYES}, {"name": "the LEADER"}):
        page = get(app, **query)
        assert "[name" not in page and "[file" not in page  # shown as the record writes them
        assert "<b>leader</b>" not in page and "&lt;b&gt;leader&lt;/b&gt; 1.xlsx" in page
        assert "<script" not in page and "<i>Account</i>" not in page
    assert "the leader &lt;script&gt;" in get(app, link=SECOND)
    # a person of such a name can be added, and is asked about like any other
    post(app, "/person/add", name="DELETED LEADER", who="new")
    assert not app.flash[1]
    page = get(app)
    assert '<span class="q">DELETED LEADER</span>' in people(page)
    r = app.handle(Request("GET", "/log", {}, dict(HOST)))
    assert r.status == 200


def test_a_person_with_a_confirmed_account_stays_until_the_answer_is_changed(app, conn):
    add_sokolov(conn)
    assert "Remove ALEXANDER SOKOLOV" in words(people(get(app)))
    post(app, "/identity/decide", id=FIRST, status="confirmed", note="He says so.")
    page = people(get(app))
    assert "A person with a confirmed account cannot be removed." in page
    assert "/person/remove" not in page
    post(app, "/person/remove", id=ADDED)
    assert app.flash[1] and ADDED in {r[0] for r in conn.execute("SELECT id FROM persons")}
    post(app, "/identity/decide", id=FIRST, status="rejected", note="He does not.")
    post(app, "/person/remove", id=ADDED)
    assert app.flash[0].startswith("Person removed.") and status(conn) == {}


def test_accounts_that_came_with_a_later_file_wait_until_the_expert_looks(app, conn):
    add_sokolov(conn)
    with conn:
        conn.execute(
            "INSERT INTO accounts VALUES ('acct:item2:Signal:s1', 'item2', 'Contacts!99', NULL,"
            " 'Signal', 's1', 'Alexander S')"
        )
    page = get(app)
    assert "1 account not listed yet carries a name on this page." in words(page)
    assert "2 accounts to decide" in state(page) and len(status(conn)) == 2  # drawing adds none
    post(app, "/identity/look")
    assert app.flash == ("Looked again: 1 new account to decide.", False)
    assert "3 accounts to decide" in state(get(app)) and set(status(conn).values()) == {"proposed"}
    post(app, "/identity/look")
    assert app.flash == ("Looked again: nothing new.", False)


# ---------------------------------------------------------------- the page as a page


class _Tags(HTMLParser):
    def __init__(self, page: str) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.heads: list[int] = []
        self.wants: list[str] = []  # ids a label, a heading's owner or a link here points to
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if "id" in a:
            self.ids.append(a["id"])
        if re.fullmatch(r"h[1-6]", tag):
            self.heads.append(int(tag[1]))
        if tag == "label" and "for" in a:
            self.wants.append(a["for"])
        self.wants += a.get("aria-labelledby", "").split()
        if tag == "a" and a.get("href", "").startswith("#"):
            self.wants.append(a["href"][1:])


def test_every_label_and_jump_lands_and_no_heading_level_is_passed_over(app, conn):
    pages = [get(app)]
    add_sokolov(conn)
    pages += [get(app, **q) for q in ({}, {"link": SECOND}, {"account": TELEGRAM, "person": REYES})]
    for page in pages:
        t = _Tags(page.split("</header>", 1)[1])
        assert len(t.ids) == len(set(t.ids)), Counter(t.ids).most_common(1)
        assert set(t.wants) <= set(_Tags(page).ids)
        assert t.heads[0] == 1 and t.heads.count(1) == 1
        assert all(b <= a + 1 for a, b in zip(t.heads, t.heads[1:], strict=False)), t.heads
        # the question is a heading its answers are named by
        assert "role='radiogroup' aria-labelledby='q1'" in page


def test_a_long_name_breaks_where_its_line_ends():
    """A name or a file name can be one run of letters. In the head of a table, which keeps to one
    line elsewhere, it would lie over the next file's name. The rest of the page breaks one as every
    page does (tests/test_case_file_other_pages.py)."""
    cells = ".pg-identities .ids-t :is(th, td) { white-space: normal; overflow-wrap: anywhere; }"
    assert cells in CSS


def test_the_activity_record_keeps_which_question_was_open_and_no_typed_name(conn):
    add_sokolov(conn)

    def kept(**query: str) -> dict:
        return activity.view_payload(conn, "/identities", session="s", query=query)

    assert kept(link=FIRST)["query"] == {"link": FIRST}
    assert kept(account=TELEGRAM, person=REYES)["query"] == {"account": TELEGRAM, "person": REYES}
    for free in ({"name": "Smith and Jones"}, {"link": "Smith"}, {"person": "Smith"}):
        p = kept(**free)
        assert "query" not in p and p["query_left_out"] == 1 and "Smith" not in json.dumps(p)


def test_the_forms_whose_words_are_kept_are_the_ones_the_page_sends(app, conn):
    add_sokolov(conn)
    page = get(app) + get(app, name="SUBJECT-1") + get(app, account=TELEGRAM, person=REYES)
    sends = set(re.findall(r'<form method="post" action="(/(?:person|identity)/[^"]+)"', page))
    assert identity_pages.KEPT <= sends
    assert sends - identity_pages.KEPT == {"/person/remove", "/identity/look"}  # nothing is typed

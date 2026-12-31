"""One record (/evidence): one message, call, attachment or contact a claim uses, the question it
puts to the examiner, and what a decision there records. The last matters most: a decision is
never recorded by accident, in part, or on another record than the one the page showed.
Synthetic demo case only."""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote

import pytest

from core import encryption, pipeline
from core.casework import cases
from core.casework.jobs import Job
from core.contracts import EvidenceStatus, ExcerptSplit
from core.db import connect
from core.enrich.records import TEXTS_APART
from core.ingest.account_codes import encoder
from core.report.html import (
    TWO_TEXTS,
    group_call_note,
    held_message_note,
    written_twice_note,
)
from core.restore.store import add_exhibit
from core.review import actions, activity, audit_log
from core.review.actions import ReviewError
from core.review.redecide import redecide
from core.review.status import claim_state
from eval import demo
from tests.test_quote_pages import import_lists, two_lengths
from ui import record_page
from ui.app import App, Request, Response

PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}
NAME = "Pat Examiner"
EXPERT = f"expert:{NAME}"
M946, M947, M948 = (f"msg:item1:Chats!{n}" for n in (946, 947, 948))
READ = "It shows the date and the sender."


# ---------------------------------------------------------------- a case to look at or change


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    """The demo case's folder, built once."""
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    return demo.cases_dir(root)


def _open(home: Path, expert: str | None = NAME) -> App:
    (case,) = cases.list_cases(home)
    app = App(home=home, port=PORT, expert=expert, model_check=None)
    app.open_case(case)
    return app


@pytest.fixture(scope="module")
def demo_app(built) -> App:
    """For tests that only read."""
    return _open(built)


@pytest.fixture()
def app(built, tmp_path) -> App:
    """A copy of the case, for a test that changes it."""
    shutil.copytree(built, tmp_path / "cases")
    return _open(tmp_path / "cases")


@pytest.fixture()
def conn(app) -> Iterator[sqlite3.Connection]:
    c = connect(app.case.db)
    yield c
    c.close()


# ---------------------------------------------------------------- reading a page as a browser does


def _get(app: App, path: str, **query: str) -> Response:
    return app.handle(Request("GET", path, query, dict(HOST)))


def _page(app: App, eid: str) -> str:
    resp = _get(app, "/evidence", id=eid)
    assert resp.status == 200
    return resp.body.decode()


def _text(markup: str) -> str:
    """HTML as the reader sees it: a space between blocks, none around a word in a sentence."""
    words = re.sub(r"</?(?:span|b|a|strong|mark)\b[^>]*>", "", markup)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", words)).split())


def _between(text: str, start: str, end: str) -> str:
    assert start in text, start
    return text.split(start, 1)[1].split(end, 1)[0]


def _fact(page: str, name: str) -> str:
    """One row of "About this ...", as HTML."""
    about = _between(page, "<section class='rc-about'", "</section>")
    return _between(about, f"<dt>{name}</dt><dd>", "</dd>")


def _talk(page: str) -> str:
    return _between(page, "<section class='cv", "</section>")


def _rows(page: str) -> list[str]:
    """The conversation's messages, folded ones too, in order."""
    return re.findall(r"<li class='cv-m.*?</li>", _talk(page), re.S)


class _Reader(HTMLParser):
    """The forms of a page: where each goes, what it would send untouched, and its choices."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.forms: list[dict] = []
        self._area = ""
        self.feed(page)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self.forms.append({"action": a["action"], "sends": {}, "choices": {}, "chosen": []})
            return
        name = a.get("name", "")
        if not self.forms or not name:
            return
        form = self.forms[-1]
        if a.get("type") == "radio":
            form["choices"].setdefault(name, []).append(a.get("value", "on"))
            if "checked" in a:
                form["chosen"].append(name)
                form["sends"][name] = a.get("value", "on")
        elif tag == "input":
            form["sends"][name] = a.get("value", "")
        elif tag == "textarea":
            self._area = name
            form["sends"][name] = ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "textarea":
            self._area = ""

    def handle_data(self, data: str) -> None:
        if self._area:
            self.forms[-1]["sends"][self._area] += data


def _form(page: str, asks: str = "ask") -> dict:
    """The form of the page that asks for a decision ("ask"), a change ("change"), a decision on
    a record set aside ("aside") or a flag ("flag")."""
    for form in _Reader(page).forms:
        if form["sends"].get("asks", "").split(":")[0] == asks:
            return form
    raise AssertionError(f"the page has no form that asks {asks}")


def _asks(page: str) -> list[str]:
    return [f["sends"]["asks"] for f in _Reader(page).forms if "asks" in f["sends"]]


def _post(app: App, form: dict, **typed: str) -> Response:
    """Send a form as it was drawn, with what the examiner chose and typed."""
    return app.handle(Request("POST", form["action"], {}, dict(HOST), form["sends"] | typed))


def _send(app: App, eid: str, asks: str = "ask", **typed: str) -> Response:
    return _post(app, _form(_page(app, eid), asks), **typed)


# ---------------------------------------------------------------- what the case holds


def _items(conn: sqlite3.Connection, claim: str, record: str) -> list[str]:
    """A record's evidence ids on a claim, one for each part it was judged for."""
    return [x.id for x in claim_state(conn, claim).evidence if x.record_id == record]


def _first(app: App, claim: str, record: str) -> str:
    conn = connect(app.case.db)
    try:
        return _items(conn, claim, record)[0]
    finally:
        conn.close()


def _decisions(conn: sqlite3.Connection) -> list[tuple]:
    """Every stored decision, with its entry in the audit log beside it."""
    rows = conn.execute(
        "SELECT id, evidence_id, reviewer, status, reason, decided_at_utc FROM evidence_reviews"
        " ORDER BY rowid"
    ).fetchall()
    entries = "SELECT payload_json FROM audit_log WHERE action = 'evidence.decide'"
    logged = [json.loads(p) for (p,) in conn.execute(entries)]
    by_id = {p["review_id"]: p for p in logged}
    return [(*map(str, r), by_id.get(r[0], {}).get("reason")) for r in map(tuple, rows)]


def _busy(app: App) -> None:
    app.jobs.current = Job("audit", app.case.db, done=5, total=23)


# ---------------------------------------------------------------- one record, one question


def test_a_record_that_backs_two_parts_is_asked_once(demo_app) -> None:
    """One choice for each part, one reason, one button that counts what it records, and nothing
    chosen beforehand."""
    page = _page(demo_app, _first(demo_app, "C05", M948))
    assert "Does this message support these 2 parts of C05?" in _between(page, "<h1", "</h1>")
    (form,) = [f for f in _Reader(page).forms if f["sends"].get("asks") == "ask"]
    assert form["choices"] == {f"answer{n}": ["accepted", "dismissed"] for n in (1, 2)}
    assert form["chosen"] == [] and form["sends"]["reason"] == ""
    assert form["sends"]["item1"] != form["sends"]["item2"]
    card = _text(_between(page, "<form", "</form>"))
    assert card.count("Accept: it does Dismiss: it does not") == 2
    assert "Your reason, in one sentence. The report prints it with your name." in card
    assert "Record 2 decisions" in card and "Next: back to C05, to re-run the verdicts." in card
    assert page.count("class='primary'") + page.count("class=primary") == 1


def test_a_browser_brings_no_old_choice_back(demo_app) -> None:
    """The Back button refills a form by the names of its fields. A choice made for one part
    could come back beside another, ready to be recorded, so every choice asks it not to."""
    for claim, record in (("C05", M948), ("C05", M947), ("C03", M946)):
        choices = re.findall(
            r"<input type='radio'[^>]*>", _page(demo_app, _first(demo_app, claim, record))
        )
        assert choices and all("autocomplete='off'" in x for x in choices)
    # nor the reason of the decision it changes; a reason still being typed does come back
    ask, change = (
        re.findall(r"<textarea [^>]*name='reason'[^>]*>", _page(demo_app, _first(demo_app, *at)))[0]
        for at in (("C05", M948), ("C03", M946))
    )
    assert "autocomplete" not in ask and "autocomplete='off'" in change


def test_each_part_says_what_the_record_shows(demo_app) -> None:
    """Worked out by code: the account it was sent from and whose phone that is, and its time,
    with the date the file prints in UTC told apart from the phone's own."""
    parts = _page(demo_app, _first(demo_app, "C05", M948)).split("<div class='part'")[1:]
    assert _text(_between(parts[0], "<small>", "</small>")) == (
        "Sent from this phone's own account, tied to Daniel Petrov by the phone-owner "
        "stipulation. Whose phone it is does not say who used it."
    )
    assert _text(_between(parts[1], "<small>", "</small>")) == (
        "Sent Mar 12, 2026, 8:03:27 PM EDT. The file prints the same moment in UTC, already "
        "Mar 13: 3/13/2026 12:03:27 AM(UTC+0)."
    )
    counted = _text(_page(demo_app, _first(demo_app, "C03", M946)))
    assert "Received Mar 10, 2026, 11:15:03 AM EDT, inside these dates and between these" in counted


def _dated(conn, item: str, template: str, raw: str, start: str, end: str) -> None:  # noqa: ANN001
    """The dates one part of a claim gives, as the audit stored them."""
    (aid, params) = conn.execute(
        "SELECT a.id, a.params_json FROM evidence_items e JOIN assumptions a"
        " ON a.id = e.assumption_id WHERE a.claim_id = ? AND a.template_id = ?"
        " AND e.record_id = ?",
        (item.split(":", 1)[0], template, item.split(":", 1)[1]),
    ).fetchone()
    window = json.loads(params)["window"] | {"raw": raw, "start_utc": start, "end_utc": end}
    with conn:
        conn.execute(
            "UPDATE assumptions SET params_json = ? WHERE id = ?",
            (json.dumps(json.loads(params) | {"window": window}), aid),
        )


def test_a_record_a_day_off_an_approximate_date_says_how_far(app, conn) -> None:
    """The claim writes "on or about March 13": a record of the 12th may be the one it means, so
    its distance stands with its time, and it is never only "outside these dates"."""
    march_13 = ("On or about March 13, 2026", "2026-03-13T04:00:00Z", "2026-03-14T04:00:00Z")
    _dated(conn, f"C05:{M948}", "record_time", *march_13)
    parts = _page(app, _first(app, "C05", M948)).split("<div class='part'")[1:]
    note = (
        "This record is from March 12, 2026, 1 day before the day the claim writes. The claim's "
        "date is approximate (on or about)."
    )
    assert note in _between(parts[1], "<small>", "</small>").replace("&#x27;", "'")
    assert "days" not in _text(parts[0])
    # and on a part that counts messages, which gives its dates a verdict of their own
    _dated(conn, f"C03:{M948}", "message_count", *march_13)
    counted = _text(_page(app, _first(app, "C03", M948)))
    assert note in counted and "outside these dates" not in counted
    _dated(conn, f"C03:{M948}", "message_count", "On March 13, 2026", *march_13[1:])
    counted = _text(_page(app, _first(app, "C03", M948)))
    assert "outside these dates" in counted and "day before the day" not in counted


def test_a_part_that_counts_records_says_what_a_decision_means(app, conn) -> None:
    """Rule 3g: a dismissed record is left out of the count, so the page says so beside the
    choice, first or changed, and says nothing of a count where no part is one."""
    said = (
        "This part is a count. Accept the message if it is one of those counted. Dismiss it if it "
        "is not, and the count leaves it out."
    )
    item = _first(app, "C03", M947)
    change = _between(_page(app, item), "<summary>Change this decision", "</details>")
    assert said in _text(change)
    actions.decide_evidence(conn, item, EvidenceStatus.OPEN, EXPERT, "To read again.")
    ask = _between(_page(app, item), 'class="k-ask', "</form>")
    assert said in _text(ask) and "Your reason, in one sentence" in ask
    assert "is a count" not in _text(_page(app, _first(app, "C05", M948)))


def test_every_part_is_recorded_with_the_reason_and_leads_back_to_the_claim(app, conn) -> None:
    eids, before = _items(conn, "C05", M948), _decisions(conn)
    resp = _send(app, eids[0], answer1="accepted", answer2="dismissed", reason=f" {READ}\n")
    assert resp.status == 303 and resp.header("Location") == "/claim?id=C05"
    assert app.flash == (
        "Recorded: 1 accepted, 1 dismissed. Re-run the verdicts when you are ready; the verdict "
        "does not change until then.",
        False,
    )
    words, back = app.flash_link  # type: ignore[misc]
    assert words == "Change" and back.startswith("/evidence?id=")
    # one review for each part, each with the reason, and each in the audit log
    new = _decisions(conn)[len(before) :]
    asked = _form(_page(app, eids[0]), "change")["sends"]["item1"]
    assert asked in eids and {r[1] for r in new} == set(eids)
    assert [r[2:5] for r in new] == [(EXPERT, "accepted", READ), (EXPERT, "dismissed", READ)]
    assert [r[6] for r in new] == [READ, READ]
    assert new[0][5] == new[1][5]  # one form is one moment
    assert audit_log.verify_chain(conn)


def test_the_answers_go_to_the_parts_they_stand_beside(app, conn) -> None:
    form = _form(_page(app, _items(conn, "C05", M948)[0]))
    _post(app, form, answer1="dismissed", answer2="accepted", reason=READ)
    status = dict(conn.execute("SELECT evidence_id, status FROM evidence_reviews"))
    assert status[form["sends"]["item1"]] == "dismissed"
    assert status[form["sends"]["item2"]] == "accepted"


@pytest.mark.parametrize(
    ("typed", "says", "at_the_field"),
    [
        (
            {"answer1": "accepted", "reason": READ},
            "choose an answer for each part",
            ["Choose one of these."],
        ),
        ({"reason": READ}, "choose an answer for each part", ["Choose one of these."] * 2),
        (
            {"answer1": "accepted", "answer2": "dismissed", "reason": " \n "},
            "say why, in one sentence",
            ["Say why, in one sentence."],
        ),
        (
            {"answer1": "confirmed", "answer2": "ai_accepted", "reason": READ},
            "choose an answer for each part",
            [],
        ),
    ],
)
def test_a_refused_form_records_nothing_and_keeps_what_was_typed(
    app, conn, typed, says, at_the_field
) -> None:
    eid, before = _items(conn, "C05", M948)[0], _decisions(conn)
    resp = _send(app, eid, **typed)
    assert app.flash == (f"Not recorded: {says}", True)
    assert resp.header("Location").startswith("/evidence?id=")
    assert _decisions(conn) == before
    page = _page(app, eid)
    form = _form(page)
    assert form["sends"]["reason"] == typed["reason"]
    kept = {k: v for k, v in typed.items() if v in ("accepted", "dismissed")}
    assert {k: form["sends"].get(k) for k in kept} == kept and sorted(kept) == form["chosen"]
    assert [_text(x) for x in re.findall(r"<p class='k-err'.*?</p>", page)] == at_the_field
    if at_the_field:
        assert page.count(" autofocus") == 1  # the browser opens the page at the first gap
    # it fills the form once: the page opened again is as it was
    again = _form(_page(app, eid))
    assert again["chosen"] == [] and again["sends"]["reason"] == ""


def test_a_refused_form_fills_no_other_record_and_no_other_case(app, conn) -> None:
    eid, other = _items(conn, "C05", M948)[0], _items(conn, "C03", M946)[0]
    _send(app, eid, reason=READ)
    assert READ not in _page(app, other)
    _send(app, eid, reason=READ)
    app._record_form = record_page.Draft("/another/case.db", app._record_form.fields)
    assert READ not in _page(app, eid)
    # nor does it wait in memory once another form is sent
    _send(app, eid, reason=READ)
    app.handle(Request("POST", "/case/lock", {}, dict(HOST), {"token": app.token}))
    assert app._record_form is None


def test_a_failure_part_way_records_no_part(app, conn, monkeypatch) -> None:
    """All or none: the second part cannot be recorded, so the first is not either."""
    real, calls = actions.decide_evidence, []

    def fails_second(*args, **kw):  # noqa: ANN002, ANN003, ANN202
        calls.append(args)
        if len(calls) == 2:
            raise ReviewError("the second could not be recorded")
        return real(*args, **kw)

    monkeypatch.setattr(actions, "decide_evidence", fails_second)
    eid, before = _items(conn, "C05", M948)[0], _decisions(conn)
    entries = conn.execute(
        "SELECT COUNT(*) FROM audit_log WHERE action = 'evidence.decide'"
    ).fetchone()
    _send(app, eid, answer1="accepted", answer2="accepted", reason=READ)
    assert len(calls) == 2 and app.flash[1]
    assert _decisions(conn) == before
    assert (
        conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'evidence.decide'").fetchone()
        == entries
    )
    assert audit_log.verify_chain(conn)


def test_a_form_from_before_another_decision_records_nothing(app, conn) -> None:
    """Two tabs, or the button pressed twice: what the first form recorded stands. The link
    under its message, which nobody saw, does not pass to the message of the refusal."""
    eid = _items(conn, "C05", M948)[0]
    first = _form(_page(app, eid))
    _post(app, first, answer1="accepted", answer2="accepted", reason=READ)
    after = _decisions(conn)
    _post(app, first, answer1="dismissed", answer2="dismissed", reason="No.")
    assert "audited or decided again after the page opened" in app.flash[0] and app.flash[1]
    assert app.flash_link is None
    assert _decisions(conn) == after


def test_a_form_from_before_another_audit_records_nothing(app, conn) -> None:
    form = _form(_page(app, _items(conn, "C05", M948)[0]))
    redecide(conn, EXPERT)
    before = _decisions(conn)
    _post(app, form, answer1="accepted", answer2="accepted", reason=READ)
    assert "audited or decided again after the page opened" in app.flash[0]
    assert _decisions(conn) == before


def test_a_form_decides_only_the_parts_the_page_showed(app, conn) -> None:
    """The parts a form names are the ones the page asks about now, all of them, in its order.
    A part left out, another record's item or a part already decided records nothing."""
    form = _form(_page(app, _items(conn, "C05", M948)[0]))
    sends, before = form["sends"], _decisions(conn)
    answers = {"answer1": "accepted", "answer2": "accepted", "reason": READ}
    other = _items(conn, "C03", M946)[0]
    crossed = {"item1": sends["item2"], "item2": sends["item1"]}
    for change in ({"item2": other}, crossed, {"item1": other}, {"asks": "aside"}, {"id": other}):
        _post(app, form, **(answers | change))
        assert app.flash[1], change
    left_out = {k: v for k, v in sends.items() if not k.endswith("2")}
    _post(app, form | {"sends": left_out}, answer1="accepted", reason=READ)
    assert app.flash[1]
    assert _decisions(conn) == before


# ---------------------------------------------------------------- a decided record


def test_a_decided_record_says_who_why_and_when_and_offers_a_change(demo_app) -> None:
    page = _page(demo_app, _first(demo_app, "C03", M946))
    head = _text(page.split("<h1", 1)[1].split("<div class='k-ask", 1)[0])
    assert "Accepted: it does confirmed: accepted by an expert" in head
    assert "Demo expert (scripted from the answer key)" in head
    assert re.search(r"“Scripted demo review: [^”]+”", head)
    assert re.search(r"\w{3} \d+, \d{4}, [\d:]+ [AP]M · \d{4}-\d\d-\d\d [\d:]+ UTC", head)
    assert "C03 is now Supported (expert-confirmed)" in _text(page)
    assert _asks(page)[0].startswith("change:")  # and no form that asks as if it were open
    change = _form(page, "change")
    assert change["choices"] == {"answer1": ["accepted", "dismissed", "open"]}
    assert change["chosen"] == []
    assert "<details><summary>Change this decision</summary>" in page


def test_one_button_is_solid_also_while_the_verdicts_are_out_of_date(app, conn) -> None:
    """The one that records, on a record that waits; else the one that re-runs the verdicts."""
    waits, decided = _items(conn, "C05", M948)[0], _items(conn, "C03", M946)[0]
    _send(app, decided, "change", answer1="dismissed", reason=READ)
    for eid, leads in ((waits, "Record 2 decisions"), (decided, "Re-run verdicts")):
        page = _page(app, eid)
        assert "Verdicts are out of date" in page and ">Re-run verdicts</button>" in page
        assert re.findall(r"<button[^>]*primary[^>]*>([^<]*)<", page) == [leads]


def test_a_reopened_record_waits_again_and_keeps_every_decision(app, conn) -> None:
    eid = _items(conn, "C03", M946)[0]
    resp = _send(app, eid, "change", answer1="open", reason="I want to read it again.")
    assert resp.header("Location") == "/claim?id=C03"
    assert app.flash[0].startswith("Recorded: reopened. Re-run the verdicts")
    page = _page(app, eid)
    head = _text(page.split("<h1", 1)[1].split("<form", 1)[0])
    assert "Reopened It waits for a decision again." in head
    assert head.index("I want to read it again.") < head.index("Before that:")
    assert head.index("Before that:") < head.index("Scripted demo review")
    # asked as an open record is: nothing to reopen
    assert _form(page)["choices"] == {"answer1": ["accepted", "dismissed"]}
    _send(app, eid, answer1="dismissed", reason="It is outside the count.")
    page = _text(_page(app, eid))
    assert "Dismissed: it does not dismissed by an expert “It is outside the count.”" in page
    assert "I want to read it again." in page and "Scripted demo review" in page
    assert "When the verdicts last ran, C03 was Supported" in page  # not what it is now


def test_parts_decided_apart_each_say_their_own_and_change_alone(app, conn) -> None:
    eid = _items(conn, "C05", M948)[0]
    _send(app, eid, answer1="accepted", answer2="dismissed", reason=READ)
    page = _page(app, eid)
    assert "Decided: 1 accepted, 1 dismissed" in _text(page)
    one, two = page.split("<div class='part'><p id='p")[1:3]
    assert "Accepted: it does confirmed: accepted by an expert" in _text(one)
    assert "Dismissed: it does not dismissed by an expert" in _text(two)
    changes = [f for f in _Reader(page).forms if f["sends"].get("asks", "").startswith("change")]
    assert [len(f["choices"]) for f in changes] == [1, 1]
    _post(app, changes[1], answer1="open", reason="Once more.")
    page = _page(app, eid)
    # the reopened part is asked again; the other stands under "Already decided"
    assert "Does this message support this part of C05?" in page
    assert _form(page)["sends"]["item1"] == changes[1]["sends"]["item1"]
    assert "<h2>Already decided</h2>" in page.split("<form", 1)[1]


# ---------------------------------------------------------------- contradictions, complications


C19_RECORDS = (
    "contact:item1:Contacts!4#1",
    "msg:item1:Chats!666",
    "msg:item2:Chats!839",
    "contact:item2:Contacts!4#1",
    "contact:item2:Contacts!4#2",
)


@pytest.fixture()
def waiting(app, conn) -> str:
    """C19 with its five contradicting records waiting again, and one of their evidence ids."""
    for record in C19_RECORDS:
        for eid in _items(conn, "C19", record):
            actions.decide_evidence(conn, eid, EvidenceStatus.OPEN, EXPERT, "Read again.")
    redecide(conn, EXPERT)
    return _items(conn, "C19", "msg:item1:Chats!666")[0]


def test_a_contradiction_is_confirmed_and_the_verdicts_run_again(app, conn, waiting) -> None:
    page = _page(app, waiting)
    assert "Does this message contradict this part of C19?" in page
    words = _text(page)
    assert "Contradiction found, confirm to finalize Confirming it makes C19 Contradicted." in words
    assert "Confirm: it does Dismiss: it does not" in words
    assert "Confirm it only if the message shows that the part is wrong." in words
    assert "This re-runs the verdicts, then takes you back to C19." in words
    assert _form(page)["action"] == "/evidence/confirm"
    resp = _send(app, waiting, answer1="accepted", reason="Two people.")
    assert resp.header("Location") == "/claim?id=C19"
    assert app.flash[0].startswith("Contradiction confirmed. Verdicts re-run")
    assert claim_state(conn, "C19").decision.verdict.value == "contradicted"
    assert _decisions(conn)[-1][2:5] == (EXPERT, "accepted", "Two people.")
    assert "Confirmed: it does confirmed: accepted by an expert" in _text(_page(app, waiting))


def test_a_contradiction_is_not_confirmed_while_an_audit_runs(app, conn, waiting) -> None:
    """Confirming re-runs the verdicts, which an audit forbids. The page says so and offers no
    form; one still open from before is refused, and what was typed is not lost."""
    form, before = _form(_page(app, waiting)), _decisions(conn)
    _busy(app)
    page = _page(app, waiting)
    assert "ask" not in _asks(page)
    assert "so it waits until the audit ends" in _text(page)
    _post(app, form, answer1="accepted", reason="Two people.")
    assert "wait until the audit finishes" in app.flash[0] and app.flash[1]
    assert _decisions(conn) == before
    assert "Not recorded. You typed: “Two people.”" in _text(_page(app, waiting))


def test_a_contradiction_is_not_confirmed_on_an_unfinished_audit(
    app, conn, waiting, monkeypatch
) -> None:
    form, before = _form(_page(app, waiting)), _decisions(conn)
    real = pipeline.view_run
    stopped = {"partial": True, "status": "stopped", "claim_order": ["C19"]}
    monkeypatch.setattr(pipeline, "view_run", lambda c: {**real(c), **stopped})
    page = _page(app, waiting)
    assert "ask" not in _asks(page)
    assert "The latest audit has not finished. Resume it before you confirm" in _text(page)
    _post(app, form, answer1="accepted", reason="Two people.")
    assert "the latest audit has not finished" in app.flash[0]
    assert _decisions(conn) == before


def test_support_can_be_decided_while_an_audit_runs(app, conn) -> None:
    """As today: only what re-runs the verdicts waits for the audit."""
    eid = _items(conn, "C05", M948)[0]
    _busy(app)
    assert "The verdicts can be re-run once the audit has finished." in _text(_page(app, eid))
    _send(app, eid, answer1="accepted", answer2="accepted", reason=READ)
    assert app.flash[0].startswith("Recorded: 2 accepted.")


def test_a_complication_says_what_accepting_it_does(demo_app) -> None:
    page = _text(_page(demo_app, _first(demo_app, "C16", "msg:item1:Chats!857")))
    assert "Does this message complicate this part of C16?" in page
    assert "Once accepted, it keeps C16 from becoming Supported." in page
    assert "Next: back to C16, where 1 more record waits." in page


# ---------------------------------------------------------------- labeled irrelevant


def test_an_irrelevant_record_asks_what_its_label_should_be(app, conn) -> None:
    """No verdict rule reads a decision there, so the way to say it matters is a flag, kept once
    for each part. Accept and Dismiss stand in a fold that says they change nothing."""
    eid = _items(conn, "C05", M947)[0]
    page = _page(app, eid)
    words = _text(page)
    assert "Does this message matter to C05?" in words
    assert "Labeled irrelevant It counts for nothing in the verdict" in words
    assert _asks(page) == ["flag", "aside"]
    assert "Record 1 of" not in words  # Previous and Next step through what the rules read
    fold = _between(page, "<summary>Accept or dismiss it anyway</summary>", "</details>")
    assert "so a decision here does not change C05" in _text(fold)
    _send(app, eid, "flag", should_be="supports", note="A reply to the order.")
    assert app.flash[0].startswith("Flag saved for your error log, once for each of the 2 parts.")
    flags = conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'flag.add'").fetchone()[0]
    assert flags == 2
    assert "Flagged by you" in _text(_fact(_page(app, eid), "Label"))


def test_a_flag_with_no_choice_keeps_its_note(app, conn) -> None:
    eid = _items(conn, "C05", M947)[0]
    _send(app, eid, "flag", note="A longer note.")
    assert app.flash == ("Not recorded: choose what the label should be", True)
    assert not conn.execute("SELECT 1 FROM audit_log WHERE action = 'flag.add'").fetchone()
    page = _page(app, eid)
    assert _form(page, "flag")["sends"]["note"] == "A longer note."
    assert "Choose one of these." in page


def test_a_decision_on_an_irrelevant_record_is_kept_and_said_to_change_nothing(app, conn) -> None:
    eid = _items(conn, "C05", M947)[0]
    before = claim_state(conn, "C05").decision.verdict
    resp = _send(app, eid, "aside", answer1="accepted", answer2="dismissed", reason="A reply.")
    assert resp.header("Location").startswith("/evidence?id=")  # nothing on the claim waits on it
    assert app.flash[0] == (
        "Recorded: 1 accepted, 1 dismissed. The verdict on C05 does not read this record, so it "
        "does not change."
    )
    words = _text(_page(app, eid))
    by = "by Pat Examiner: “A reply.”"
    assert f"Part 1: Accepted {by} · confirmed: accepted by an expert" in words
    assert f"Part 2: Dismissed {by}" in words
    redecide(conn, EXPERT)
    assert claim_state(conn, "C05").decision.verdict == before


def test_parts_with_different_labels_ask_only_about_what_the_rules_read(demo_app) -> None:
    """An attachment that bears on one part of C20 and is labeled irrelevant to the other."""
    page = _page(demo_app, _first(demo_app, "C20", "att:item1:Chats!672:1"))
    assert "Does this attachment support this part of C20?" in page
    assert "Labeled irrelevant to part 2: accept or dismiss it anyway" in page
    label = _text(_fact(page, "Label"))
    assert label.startswith("supports, for part 1; irrelevant, for part 2")


# ---------------------------------------------------------------- who decided before


def _earlier(conn: sqlite3.Connection, eid: str, kind: str, status: str, reason: str) -> None:
    """A decision stored by the AI reviewer or by counsel, which this page never makes."""
    who = {"ai": "ai:gemma-3-12b", "counsel": "counsel:Dana Roe"}[kind]
    run = conn.execute("SELECT id FROM model_runs LIMIT 1").fetchone()[0] if kind == "ai" else None
    with conn:
        conn.execute(
            "INSERT INTO evidence_reviews (id, evidence_id, seq, reviewer_kind, reviewer, status,"
            " reason, model_run_id, decided_at_utc) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)",
            (f"rv:{eid}#1", eid, kind, who, status, reason, run, "2026-12-24T18:30:00.12Z"),
        )


@pytest.mark.parametrize(
    ("kind", "status", "says"),
    [
        (
            "ai",
            "ai_accepted",
            "AI-accepted, awaiting your decision ai_reviewed: AI-reviewed, not confirmed "
            "Accepted by the AI reviewer: It has the words. Not confirmed by an expert.",
        ),
        (
            "ai",
            "dismissed",
            "Dismissed by the AI reviewer, not reviewed by you It waits for your decision. "
            "Dismissed by the AI reviewer: It has the words.",
        ),
        (
            "counsel",
            "counsel_accepted",
            "Accepted by counsel, awaiting your decision counsel_reviewed, not confirmed by an "
            "expert Accepted by counsel Dana Roe, not an expert: “It has the words.”",
        ),
    ],
)
def test_an_earlier_decision_names_who_made_it_and_the_form_stays_open(
    app, conn, kind, status, says
) -> None:
    eids = _items(conn, "C05", M948)
    for eid in eids:
        _earlier(conn, eid, kind, status, "It has the words.")
    page = _page(app, eids[0])
    head = _text(page.split("<h1", 1)[1].split("<form", 1)[0])
    assert says in head
    assert "confirmed: accepted by an expert" not in page
    assert _form(page)["choices"]["answer1"] == ["accepted", "dismissed"]
    # the examiner's own decision then stands first, and the earlier one stays under it
    _send(app, eids[0], answer1="accepted", answer2="accepted", reason=READ)
    words = _text(_page(app, eids[0]))
    assert "Accepted: it does confirmed: accepted by an expert" in words
    assert "It has the words." in words.split("Before that:", 1)[1]


def test_parts_that_wait_differently_each_say_how(app, conn) -> None:
    one, two = _items(conn, "C05", M948)
    _earlier(conn, one, "ai", "ai_accepted", "It has the words.")
    page = _page(app, one)
    assert "2 parts wait for your decision" in _text(page)
    parts = [_text(x) for x in page.split("<div class='part'")[1:3]]
    assert sum("AI-accepted, awaiting your decision" in x for x in parts) == 1
    assert sum("Not reviewed It counts only if you accept it." in x for x in parts) == 1


def test_a_withheld_reason_keeps_its_warning_and_its_acknowledge_form(app, conn) -> None:
    eid = _items(conn, "C05", M948)[0]
    with conn:
        conn.execute(
            "UPDATE evidence_items SET rationale = 'He is guilty of it.' WHERE id = ?", (eid,)
        )
    page = _page(app, eid)
    assert "He is guilty" not in page
    note = _between(page, "<div class='k-note you'>", "<form method")
    assert "Rationale withheld; needs expert review" in note
    assert "is withheld: the note above the form says why" in _text(page)
    assert "Needs expert review" in _text(_fact(page, "Label"))
    ack = next(f for f in _Reader(page).forms if f["action"] == "/rationale/acknowledge")
    resp = _post(app, ack)
    # back at the notice itself, which now says who acknowledged it
    anchor = resp.header("Location").split("#", 1)[1]
    page = _page(app, eid)
    assert f"<p id='{html.escape(html.unescape(anchor))}'" in page or "<p id='ev:" in page
    assert "Acknowledge the withheld rationale" not in page and NAME in page


def test_an_irrelevant_record_with_a_withheld_reason_does_wait(app, conn) -> None:
    eid = _items(conn, "C05", M947)[0]
    assert "nothing waits for you here" in _page(app, eid)
    with conn:
        conn.execute(
            "UPDATE evidence_items SET rationale = 'He is guilty of it.' WHERE id = ?", (eid,)
        )
    page = _page(app, eid)
    assert "nothing waits for you here" not in page
    assert "Acknowledge the withheld rationale" in page


def test_with_no_name_the_page_asks_for_it_and_offers_no_decision(built, tmp_path) -> None:
    shutil.copytree(built, tmp_path / "cases")
    app = _open(tmp_path / "cases", expert=None)
    for claim, record in (("C05", M948), ("C05", M947), ("C03", M946)):
        page = _page(app, _first(app, claim, record))
        assert _asks(page) == [], record
        assert "Enter your name to" in page and "name='name'" in page
        assert len(_rows(page)) == 21 and "<dt>In the file</dt>" in page  # everything to read


# ---------------------------------------------------------------- the conversation


def test_the_conversation_shows_five_each_side_and_counts_the_rest(demo_app) -> None:
    page = _page(demo_app, _first(demo_app, "C05", M948))
    talk = _talk(page)
    folds = [
        _text(x) for x in re.findall(r"<details class='cv-more[^>]*><summary>.*?</summary>", talk)
    ]
    assert folds == [
        "6 earlier messages, Feb 20 to Feb 27, 2026",
        "5 later messages, Mar 16 to Mar 28, 2026",
    ]
    assert "21 messages in item1.xlsx, Feb 20 to Mar 28, 2026" in _text(talk)
    ids = [_text(_between(row, "<dt>Record id</dt>", "</dd>")) for row in _rows(page)]
    assert ids == [f"msg:item1:Chats!{n}" for n in range(938, 959)]  # every one, once, in order
    in_view = re.sub(r"<details class='cv-more.*?</ol></details>", "", talk, flags=re.S)
    assert in_view.count("<li class='cv-m") == 10
    # the record is marked once, and is where the phone's link to the conversation lands
    (target,) = [row for row in _rows(page) if "target" in row.split(">", 1)[0]]
    assert "id='this' aria-current='true'" in target and "This record" in target
    assert "<a class='rc-jump' href='#this'>" in page


def _marks(row: str) -> list[str]:
    """What marks a message, under its words."""
    if "<div class='g'>" not in row:
        return []
    marks = _between(row, "<div class='g'>", "</div>").replace("</span><span", "</span>|<span")
    return [_text(x) for x in marks.split("|")]


def test_the_rows_say_what_the_document_and_the_exhibits_do_with_them(demo_app) -> None:
    rows = {
        _text(_between(row, "<dt>Record id</dt>", "</dd>")).rsplit("!", 1)[1]: row
        for row in _rows(_page(demo_app, _first(demo_app, "C05", M948)))
    }
    exhibit = "In Government Exhibit 4 (synthetic demo)"
    assert _marks(rows["948"]) == ["This record", "Quoted in paragraph 6", exhibit]
    assert _marks(rows["949"]) == ["Not quoted", exhibit]
    assert _marks(rows["950"]) == ["Not quoted"]
    assert _marks(rows["951"]) == ["Quoted in paragraph 6"]
    assert _marks(rows["953"]) == []
    # the quoted words are marked in the message itself
    assert _text(_between(rows["948"], "<mark>", "</mark>")) == "need 2 more by friday"


def test_the_foot_says_what_a_missing_message_can_mean(app, conn) -> None:
    """The coverage of the file, always in view: never that something did not happen."""
    eid = _items(conn, "C05", M948)[0]
    source = conn.execute("SELECT source_id FROM messages WHERE id = ?", (M948,)).fetchone()[0]
    says = {
        "curated_report": "is a curated report: whoever made it chose which records went in",
        "full_extraction": "which does not say that it was never sent",
        "unknown": "Nothing says whether",
    }
    for fidelity, words in says.items():
        with conn:
            conn.execute("UPDATE sources SET fidelity = ? WHERE id = ?", (fidelity, source))
        foot = _text(_talk(_page(app, eid)).split("<div class='cv-foot", 1)[1])
        assert words in foot, fidelity
        assert "observed Every message is read straight from item1.xlsx, Chats sheet." in foot


def test_a_fold_lists_the_nearest_and_counts_what_it_leaves_out(demo_app, monkeypatch) -> None:
    monkeypatch.setattr(record_page, "DRAWN", 2)
    page = _page(demo_app, _first(demo_app, "C05", M948))
    talk = _text(_talk(page))
    assert "6 earlier messages, Feb 20 to Feb 27, 2026 The nearest 2 are listed." in talk
    assert "The file holds 4 more before them in this conversation." in talk
    assert "The file holds 3 more after them in this conversation." in talk
    assert len(_rows(page)) == 14


def test_the_page_asks_the_case_no_more_questions_for_a_longer_conversation(app, conn) -> None:
    """One query for each kind of thing, whatever number of messages: a real case has 200,000."""

    def asked(eid: str) -> int:
        c, seen = connect(app.case.db), []
        try:
            record_page._marks(c)  # kept from here on
            c.set_trace_callback(seen.append)
            assert record_page.evidence_page(c, app._page(), eid)
        finally:
            c.close()
        return len(seen)

    long, short = _items(conn, "C16", "msg:item1:Chats!857")[0], _items(conn, "C05", M948)[0]
    assert len(_rows(_page(app, long))) > 5 * len(_rows(_page(app, short)))
    assert asked(long) <= asked(short) + 10


def test_a_group_chat_names_its_members_and_whom_a_message_went_to(app, conn) -> None:
    """In a conversation of more than two, a message this phone sent to only some of the others
    says to whom, again on each row: two in a row can have gone to two people. One to one, and
    where it went to all of them, nothing is added."""
    eid = _items(conn, "C05", M948)[0]
    one_to_one = _page(app, eid)
    assert "<small>to " not in _talk(one_to_one) and "other accounts" not in one_to_one
    source, chat = conn.execute(
        "SELECT t.source_id, t.app FROM threads t JOIN messages m ON m.thread_id = t.id"
        " WHERE m.id = ?",
        (M948,),
    ).fetchone()
    names = ["Ana <b>Lopez</b>", "the leader", 'Marcus "Deleted" Reyes', "", "Борис"]
    with conn:
        for n in range(8):
            conn.execute(
                "INSERT INTO accounts (id, source_id, locator, device_id, app, identifier,"
                " display_name) VALUES (?, ?, 'Chats', NULL, ?, ?, ?)",
                (f"acct:x:{n}", source, chat, f"8001{n}", names[n % 5]),
            )
            conn.execute(
                "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
                (M948, f"acct:x:{n}"),
            )
        conn.execute(
            "UPDATE messages SET sender_account_id = 'acct:x:0' WHERE id = ?",
            ("msg:item1:Chats!949",),
        )
        conn.execute(
            "UPDATE message_recipients SET account_id = 'acct:x:2' WHERE message_id = ?",
            ("msg:item1:Chats!955",),
        )
    page = _page(app, eid)
    head = _text(_between(page, "<header class='cv-head'>", "</header>"))
    assert "Between 7001001 (this phone) and 9 other accounts" in head
    assert "The 9 other accounts" in head
    assert "80010 (account name Ana <b>Lopez</b>)" in head  # HTML in a name shows as text
    assert "80011 (account name the leader)" in head and "80013 80014" in head
    rows = {_text(_between(r, "<dt>Record id</dt>", "</dd>")): r for r in _rows(page)}
    assert "<b>Lopez</b>" in _text(rows["msg:item1:Chats!949"])
    who = {
        rid[-3:]: _text(_between(r, "<span class='w'>", "<div class='b'>"))
        for rid, r in rows.items()
    }
    assert who["954"] == "This phone to 5551234" and who["955"] == "This phone to 80012"
    assert "Sent to 80012" in _text(rows["msg:item1:Chats!955"])
    assert "to" not in who["948"].split() and "to" not in who["951"].split()
    sent_to = _text(_fact(page, "Sent to"))
    assert sent_to.startswith("9 accounts 5551234, 80010, 80011")


def test_a_direction_the_file_does_not_give_is_said(app, conn) -> None:
    eid = _items(conn, "C05", M948)[0]
    assert "direction unknown" not in _page(app, eid)
    with conn:
        conn.execute("UPDATE messages SET direction = 'unknown' WHERE id IN (?, ?)", (M947, M948))
    page = _page(app, eid)
    unknown = [row for row in _rows(page) if "direction unknown" in row]
    assert len(unknown) == 2 and all("This phone" in row for row in unknown)
    assert not any(row.startswith("<li class='cv-m out") for row in unknown)
    assert "direction unknown" in _text(_between(page, "<div class='rc-msg'>", "</p></div>"))


def test_a_record_with_no_time_says_so_and_claims_no_time_for_it(app, conn) -> None:
    eid = _items(conn, "C05", M948)[0]
    with conn:
        conn.execute("UPDATE messages SET ts_utc = NULL, ts_raw = '' WHERE id = ?", (M948,))
    page = _page(app, eid)
    words = _text(page)
    assert "The file gives it no usable time." in words
    assert "No time given" in _text(_fact(page, "In the file"))
    fold = _between(page, "<details class='cv-more'><summary>", "</summary>")
    assert fold == "16 messages with a time, Feb 20 to Mar 16, 2026"
    assert "earlier message" not in words and "later message" not in words
    assert "<h3 class='cv-day'>No usable time</h3>" in page


def test_the_only_message_of_a_conversation_does_not_read_as_all_there_was(app, conn) -> None:
    with conn:
        conn.execute(
            "INSERT INTO threads SELECT 'thr:lone', source_id, locator, device_id, app, title"
            " FROM threads WHERE id = (SELECT thread_id FROM messages WHERE id = ?)",
            (M948,),
        )
        conn.execute("UPDATE messages SET thread_id = 'thr:lone' WHERE id = ?", (M948,))
    page = _page(app, _items(conn, "C05", M948)[0])
    talk = _text(_talk(page))
    assert "The only message item1.xlsx holds in this conversation, Mar 12, 2026" in talk
    assert "Others may exist that the file does not hold." in talk
    assert "a message missing here may have been left out" in talk
    assert len(_rows(page)) == 1 and "cv-more" not in _talk(page)


def test_a_message_that_is_only_attachments_names_them(app, conn) -> None:
    eid = _items(conn, "C05", M947)[0]
    source = conn.execute("SELECT source_id FROM messages WHERE id = ?", (M947,)).fetchone()[0]
    with conn:
        conn.execute("UPDATE messages SET body = '' WHERE id = ?", (M947,))
        for n, name in enumerate(("IMG leader <i>.HEIC", None), 1):
            conn.execute(
                "INSERT INTO attachments (id, source_id, locator, message_id, file_name)"
                " VALUES (?, ?, 'Chats!947', ?, ?)",
                (f"att:item1:Chats!947:{n}", source, M947, name),
            )
    page = _page(app, eid)
    for part in (_between(page, "<div class='rc-msg'>", "<p>"), _talk(page)):
        assert "Attachment, no text. IMG leader <i>.HEIC No file name" in _text(part)


def test_a_long_text_is_cut_beside_the_question_and_whole_in_its_conversation(app, conn) -> None:
    text = "new handle. same me\n\n" + "A long story about a van that never ends. " * 60
    with conn:
        conn.execute("UPDATE messages SET body = ? WHERE id = ?", (text, M946))
    page = _page(app, _items(conn, "C03", M946)[0])
    shown = _between(page, "<div class='rc-msg'>", "<h2")
    assert f"Shown in part: it has {len(text):,} characters." in _text(shown)
    assert "The label rests on these words: “new handle. same me”" in _text(shown)
    assert len(_text(_between(shown, "<div class='rc-x'>", "</div>"))) <= record_page.LONG + 10
    assert _text(_talk(page)).count("a van that never ends.") == 60


def test_a_forwarded_copy_is_not_said_to_be_its_senders_own_words(app, conn) -> None:
    """The caution stands before the form and on the row, the lines that say who sent it and
    when are left out, and a forwarded neighbour is marked too."""
    with conn:
        conn.execute(
            "UPDATE messages SET forwarded = 1 WHERE id IN (?, ?)", (M948, "msg:item1:Chats!950")
        )
    page = _page(app, _items(conn, "C05", M948)[0])
    caution = "Forwarded: shown as sent by whoever forwarded it"
    before = page.split("<form", 1)[0]
    assert caution in before.split("<div class='k-note'>", 1)[1]
    assert "Sent from this phone's own account" not in page
    marked = [row for row in _rows(page) if caution in row]
    assert ["target" in row for row in marked] == [True, False]


def test_a_record_of_two_texts_says_which_was_sent_is_not_known(app, conn) -> None:
    """The report's own sentence stands before the form and on the row, both texts are drawn, and
    nothing is worked out from the words. Beside the messages around it, it speaks of quoted words
    only where the document or an exhibit quotes some."""
    ids = M948, "msg:item1:Chats!949", "msg:item1:Chats!951"
    with conn:
        for rid in ids:
            conn.execute(
                "UPDATE messages SET body = body || ? WHERE id = ?",
                (f"{TEXTS_APART}bring 3 instead", rid),
            )
    page = _page(app, _items(conn, "C05", M948)[0])
    before = page.split("<form", 1)[0]
    assert _text(before.split("<div class='k-note'>", 1)[1]).startswith(TWO_TEXTS)
    shown = _text(_between(page, "<div class='rc-msg'>", "<h2"))
    assert "need 2 more by friday" in shown and "bring 3 instead" in shown
    assert "Sent from this phone's own account" not in page
    rows = {
        _text(_between(row, "<dt>Record id</dt>", "</dd>")).rsplit("!", 1)[1]: _text(row)
        for row in _rows(page)
    }
    short = TWO_TEXTS.replace(", and the words quoted may be in only one of them", "")
    assert short != TWO_TEXTS
    assert {n for n, row in rows.items() if TWO_TEXTS in row} == {"948", "951"}
    assert {n for n, row in rows.items() if short in row} == {"949"}
    assert all(
        row.count("bring 3 instead") == (n in ("948", "949", "951")) for n, row in rows.items()
    )


# ---------------------------------------------------------------- calls, contacts


def _any(conn: sqlite3.Connection, kind: str, stance: str = "supports") -> tuple[str, str]:
    """(evidence id, record id) of a record of one kind that a claim uses."""
    return conn.execute(
        "SELECT id, record_id FROM evidence_items WHERE record_id LIKE ? AND stance = ?"
        " ORDER BY id LIMIT 1",
        (f"{kind}:%", stance),
    ).fetchone()


def test_a_call_stands_among_the_messages_near_it_and_each_names_its_own(app, conn) -> None:
    """They are from several conversations, so the page never reads them as one."""
    eid, rid = _any(conn, "call")
    page = _page(app, eid)
    words = _text(page)
    assert "Does this call support these 2 parts of C09?" in words
    assert "Placed Mar 9, 2026, 7:58:02 PM EDT, 2 min 3 s long." in words
    assert _text(_fact(page, "Length")) == "2 min 3 s"
    with conn:
        conn.execute("UPDATE calls SET duration_s = NULL WHERE id = ?", (rid,))
    assert _text(_fact(_page(app, eid), "Length")) == "Not given"
    with conn:
        two_lengths(conn, rid)
    twice = _page(app, eid)
    assert _text(_fact(twice, "Length")) == (
        "The record writes two different lengths Which one is right is not known: open the "
        "record in the tool that made the export"
    )
    # and both stand before the form, in the report's own words
    assert _noted(twice) == (
        "This call writes two different lengths, and none is stored: 62 s, 75 s."
    )
    assert "+12125550122, account name Marc Garage" in _text(_fact(page, "To"))
    talk = _text(_talk(page))
    assert "Messages around this call 10 messages near this call" in talk
    assert "from 2 conversations, listed by time. They are not one conversation." in talk
    assert "after the message above" not in talk
    rows = _rows(page)
    others = [row for row in rows if rid not in row]
    assert len(rows) == 11 and len(others) == 10
    assert all("conversation " in _text(_between(r, "<div class='g'>", "</div>")) for r in others)
    # and whom each one this phone sent went to
    out = [r for r in others if r.startswith("<li class='cv-m out")]
    assert out and all("This phone to " in _text(r) for r in out)


def _noted(page: str) -> str:
    """What stands between the record and the form."""
    note = re.search(r"<div class='k-note[^']*'>(.*?)</div>", page.split("<form", 1)[0], re.S)
    return _text(note[1]) if note else ""


def test_a_call_that_names_several_people_names_them_all_before_the_form(app, conn) -> None:
    """The case stores the first of each side. The report's own note with everyone stands between
    the record and the form and on the call's own row, and nothing is worked out from who is
    stored."""
    eid, rid = _any(conn, "call")
    assert _noted(_page(app, eid)) == ""
    frm, to = conn.execute(
        "SELECT from_account_id, to_account_id FROM calls WHERE id = ?", (rid,)
    ).fetchone()
    more, number = conn.execute(
        "SELECT id, identifier FROM accounts WHERE source_id = 'item1' AND app = 'Phone'"
        " AND id NOT IN (?, ?) ORDER BY id",
        (frm, to),
    ).fetchone()
    code = encoder(conn, "item1")
    sides = {"callers": code([frm]), "callees": code([to, more])}
    with conn:
        import_lists(conn, rid, {"calls_naming_several_on_a_side": {rid: sides}})
    page = _page(app, eid)
    note = _text(group_call_note(conn, rid))
    assert note.startswith("This call names, or may name, more than one caller or callee")
    assert "+12125550122" in note and number in note
    assert _noted(page) == note
    (row,) = [row for row in _rows(page) if rid in row]
    assert note in _text(row)
    assert "Placed Mar 9, 2026" not in _text(page) and "Placed from" not in _text(page)


@pytest.mark.parametrize("kind", ["message", "call"])
def test_a_record_that_writes_its_sides_twice_never_reads_as_naming_nobody(app, conn, kind) -> None:
    """The case stores such a record with no side and no direction, though its file names people:
    the page gives the report's note with everyone read on it, and says a side is not known,
    never that the file does not say."""
    if kind == "call":
        eid, rid = _any(conn, "call")
        table, sides = "calls", "from_account_id = NULL, to_account_id = NULL"
    else:
        eid, rid = _items(conn, "C05", M948)[0], M948
        table, sides = "messages", "sender_account_id = NULL, sender_raw = NULL"
    two = [
        a for (a,) in conn.execute("SELECT id FROM accounts WHERE source_id = 'item1' ORDER BY id")
    ][:2]
    listed = [*encoder(conn, "item1")(two), "someone who could not be read from it"]
    with conn:
        conn.execute(f"UPDATE {table} SET direction = 'unknown', {sides} WHERE id = ?", (rid,))
        conn.execute("DELETE FROM message_recipients WHERE message_id = ?", (rid,))
        import_lists(conn, rid, {"records_with_sides_written_twice": {rid: listed}})
    page = _page(app, eid)
    note = _text(written_twice_note(conn, rid))
    assert note.startswith("This record writes who is on it, or which way it went, more than once")
    assert note.endswith("and someone who could not be read from it.")
    assert _noted(page) == note
    names = ("From", "To") if kind == "call" else ("Sent by", "Sent to")
    for name in names:
        assert _text(_fact(page, name)) == "Not known Mabillon could not read it from the file"
    shown = _text(_between(page, "<div class='rc-msg'>", "<h2"))
    if kind == "call":
        assert "From an unknown account to an unknown account" in shown
    else:
        assert "Sender not known · direction unknown" in shown
        (row,) = [row for row in _rows(page) if "target" in row.split(">", 1)[0]]
        assert "Sender not known" in _text(row) and note in _text(row)
    words = _text(page)
    for untrue in ("does not say", "does not name", "Sender not given"):
        assert untrue not in words, untrue


def test_a_message_not_shown_as_sent_says_why_it_has_no_sender(app, conn) -> None:
    """The page says what the file's own columns say, before the form and on the message's row."""
    eid = _items(conn, "C05", M948)[0]
    with conn:
        conn.execute(
            "UPDATE messages SET direction = 'unknown', sender_account_id = NULL, sender_raw = NULL"
            " WHERE id = ?",
            (M948,),
        )
        import_lists(conn, M948, {"messages_not_shown_as_sent": {M948: [["Status", "Unsent"]]}})
    page = _page(app, eid)
    note = _text(held_message_note(conn, M948))
    assert note == (
        'The file does not show this message as sent: its Status is "Unsent". No sender and no'
        " direction is stored for it."
    )
    assert _noted(page) == note
    (row,) = [row for row in _rows(page) if "target" in row.split(">", 1)[0]]
    assert note in _text(row)


def test_a_call_with_no_message_near_it_says_what_was_looked_at(app, conn, monkeypatch) -> None:
    monkeypatch.setattr(record_page, "context_ids", lambda *a, **k: ())
    page = _page(app, _any(conn, "call")[0])
    about = _text(page.split("<h2 id='about'>", 1)[1])
    assert "item1.xlsx holds no message near this call." in about
    assert "so a message missing here may have been left out" in about
    assert "Local times are derived from UTC and the phone's time zone." in about
    assert "rc-alone" in page and "class='cv " not in page and "#this" not in page


def test_a_contact_has_no_conversation_and_no_time(app, conn) -> None:
    page = _page(app, _any(conn, "contact")[0])
    words = _text(page)
    assert "Does this contact support this part of C01?" in words
    assert "A contact has no conversation, and Mabillon reads no time for it." in words
    assert _text(_fact(page, "Saved as")) == "Marc Garage"
    assert _text(_fact(page, "Number or account")) == "+12125550122"
    filed = _text(_fact(page, "In the file"))
    assert filed.startswith("item1.xlsx, Contacts sheet, row 3 Record id contact:")
    assert "UTC" not in filed and "Printed" not in filed
    assert "A row number is the spreadsheet's own, not the report's # column." in words


def test_an_attachment_stands_on_the_message_it_came_with(app, conn) -> None:
    page = _page(app, _first(app, "C20", "att:item1:Chats!672:1"))
    assert "Attached to a message from +12125550111 (this phone)" in _text(page)
    (target,) = [row for row in _rows(page) if "target" in row.split(">", 1)[0]]
    assert _marks(target)[0] == "This record is its attachment"
    filed = _text(_fact(page, "In the file"))
    assert "Its message: 2026-03-25 16:44:02 UTC" in filed
    assert "Its message's record id msg:item1:Chats!672" in filed


def test_the_message_of_an_attachment_says_when_it_holds_two_texts(app, conn) -> None:
    """The page asks about the file, so its caution says nothing of the message's words: the note
    stands on the message's own row, and speaks of no quoted words."""
    with conn:
        conn.execute(
            "UPDATE messages SET body = body || ? WHERE id = 'msg:item1:Chats!672'",
            (f"{TEXTS_APART}the other text",),
        )
    page = _page(app, _items(conn, "C20", "att:item1:Chats!672:1")[0])
    (target,) = [row for row in _rows(page) if "target" in row.split(">", 1)[0]]
    short = TWO_TEXTS.replace(", and the words quoted may be in only one of them", "")
    assert "the other text" in _text(target)
    assert _marks(target)[0] == "This record is its attachment" and short in _marks(target)
    assert short not in _text(page.split("<section class='cv", 1)[0])


def test_the_file_and_row_and_an_untested_format_are_always_in_view(demo_app) -> None:
    for claim, record in (("C05", M948), ("C05", M947), ("C03", M946)):
        filed = _text(_fact(_page(demo_app, _first(demo_app, claim, record)), "In the file"))
        assert f"item1.xlsx, Chats sheet, row {record.rsplit('!', 1)[1]}" in filed
        assert f"Record id {record}" in filed
        assert "Untested export format: check it against the source tool." in filed


# ---------------------------------------------------------------- what is known of the record


def test_other_claims_that_use_the_record_are_named_strongest_first(demo_app) -> None:
    page = _page(demo_app, _first(demo_app, "C03", M946))
    assert _text(_fact(page, "Other claims")) == (
        "Accepted by an expert as support for C02 One of the 10 messages cited by the check that "
        "contradicts C04. Labeled irrelevant to C06, C18 and C19"
    )


def test_a_failed_check_the_verdict_does_not_rest_on_is_not_said_to_contradict(app, conn) -> None:
    """Rule 3g sets a failed count aside: that claim is then Contradicted by something else."""
    eid = _first(app, "C03", M946)
    assert "check that contradicts C04" in _text(_fact(_page(app, eid), "Other claims"))
    with conn:
        conn.execute(
            "UPDATE verdicts SET cited_json = json_set(cited_json, '$.checks', json('[]'),"
            " '$.evidence', json('[\"ev:another\"]')) WHERE claim_id = 'C04'"
        )
    assert "contradicts C04" not in _text(_fact(_page(app, eid), "Other claims"))


def test_where_the_document_quotes_the_message_is_a_link(demo_app) -> None:
    quoted = _fact(_page(demo_app, _first(demo_app, "C05", M948)), "Quoted in")
    assert "Paragraph 6 of the document, and Government Exhibit 4" in _text(quoted)
    assert "Tagged in item1.xlsx by whoever made that report" in _text(quoted)
    links = [html.unescape(x) for x in re.findall(r"href='([^']+)'", quoted)]
    assert links[0].startswith("/selection/context?id=") and links[1].startswith("/exhibit?id=")
    for href in links:
        path, _, query = href.partition("?")
        assert _get(demo_app, path, **dict(parse_qsl(query))).status == 200, href
    assert "<dt>Quoted in</dt>" not in _page(demo_app, _first(demo_app, "C05", M947))


@pytest.mark.parametrize("n", [1, 2])
def test_every_exhibit_a_message_may_be_in_is_named(app, conn, n) -> None:
    """Its words stand in two messages, so neither exhibit is said to hold this one."""
    twin = "msg:item1:Chats!947"
    with conn:
        for rid in (twin, "msg:item1:Chats!953"):
            conn.execute("UPDATE messages SET body = 'bring the cash tonight' WHERE id = ?", (rid,))
    for label in ("Exhibit A", "Exhibit B")[:n]:
        add_exhibit(conn, label, "bring the cash tonight", ExcerptSplit.LINE, EXPERT)
    quoted = _text(_fact(_page(app, _items(conn, "C05", twin)[0]), "Quoted in"))
    assert quoted == f"May be in {'Exhibit A' if n == 1 else 'Exhibit A and Exhibit B'}"


def test_an_account_is_tied_to_a_person_only_by_an_expert(app, conn) -> None:
    eid = _items(conn, "C05", M948)[0]
    side = _text(_fact(_page(app, eid), "Sent to"))
    assert side.startswith("5551234, account names @alex92 and @northstar No person is linked")
    account, person = (
        conn.execute(f"SELECT id FROM {table} {where} LIMIT 1").fetchone()[0]  # noqa: S608
        for table, where in (("accounts", "WHERE identifier = '5551234'"), ("persons", ""))
    )
    name = conn.execute("SELECT name FROM persons WHERE id = ?", (person,)).fetchone()[0]
    with conn:
        conn.execute(
            "INSERT INTO identity_links (id, account_id, person_id, status, tier, basis)"
            " VALUES ('il:t', ?, ?, 'proposed', 'inferred', 'the same name')",
            (account, person),
        )
    said = _text(_fact(_page(app, eid), "Sent to"))
    assert f"A link to {name} is proposed. No expert has confirmed it." in said


def test_words_the_tool_never_says_can_stand_in_the_cases_own_names(app, conn) -> None:
    """A phone labeled "Leader's phone", a person typed as "Deleted User": the page shows them
    as the case has them, and is not refused."""
    with conn:
        conn.execute("UPDATE devices SET label = ?", ("The leader's <i>phone</i>",))
        conn.execute(
            "UPDATE persons SET name = ? WHERE id IN (SELECT person_id FROM stipulations)",
            ('Guilty "Deleted" Petrov',),
        )
        conn.execute("UPDATE sources SET file_name = 'leader deleted.xlsx'")
    for claim, record in (("C05", M948), ("C05", M947), ("C03", M946)):
        page = _text(_page(app, _items(conn, claim, record)[0]))
        assert "The leader's <i>phone</i>" in page and "leader deleted.xlsx" in page


def test_an_unknown_time_zone_is_said_and_no_time_is_called_local(app, conn) -> None:
    with conn:
        conn.execute("UPDATE devices SET timezone = NULL")
    page = _page(app, _items(conn, "C05", M948)[0])
    talk = _text(_talk(page))
    assert "Times: UTC, since the phone's time zone is not known" in talk
    assert "Local times are derived" not in talk and "local time," not in talk
    assert "Mar 13, 2026, 12:03:27 AM UTC" in _text(_between(page, "<div class='rc-msg'>", "<h2"))


# ---------------------------------------------------------------- a claim that changed


def test_a_removed_claims_record_counts_for_nothing_and_says_so(app, conn) -> None:
    fields = {"token": app.token, "claim": "C05", "status": "removed"}
    eid = _items(conn, "C05", M948)[0]
    app.handle(Request("POST", "/claim/edit", {}, dict(HOST), fields))
    page = _page(app, eid)
    assert "Not in use C05 was removed, so no verdict counts this message." in _text(page)
    assert _asks(page) == ["aside"]
    assert "A proposal until you decide" not in page


def test_a_reworded_claim_says_its_parts_come_from_the_earlier_words(app, conn) -> None:
    eid = _items(conn, "C05", M948)[0]
    text = 'On March 12, 2026, PETROV wrote: "need 2 more by friday".'
    fields = {"token": app.token, "claim": "C05", "status": "edited", "text": text}
    app.handle(Request("POST", "/claim/edit", {}, dict(HOST), fields))
    words = _text(_page(app, eid))
    assert text in words
    assert "The parts below come from its earlier words." in words
    assert "Next: back to C05. Its verdict waits for the full audit." in words
    _send(app, eid, answer1="accepted", answer2="accepted", reason=READ)
    assert app.flash[0] == (
        "Recorded: 2 accepted. C05 was reworded, so its verdict waits for the full audit."
    )


def test_an_item_the_audit_no_longer_uses_changes_nothing(app, conn, monkeypatch) -> None:
    """From an earlier audit: shown as it stands, decided only in a fold, and never counted."""
    one, two = _items(conn, "C05", M948)
    real = pipeline.view_run

    def newer(c):  # noqa: ANN001, ANN202
        run = real(c)
        used = run["manifest"]["C05"]
        kept = [x for x in used["evidence"] if x != one]
        return {**run, "manifest": {**run["manifest"], "C05": {**used, "evidence": kept}}}

    monkeypatch.setattr(pipeline, "view_run", newer)
    page = _page(app, one)
    assert "This item is from an earlier audit. C05 no longer uses it" in _text(page)
    assert _asks(page) == ["aside"] and two not in html.unescape(page)
    _send(app, one, "aside", answer1="accepted", reason=READ)
    assert "The verdict on C05 does not read this record" in app.flash[0]
    assert "Accepted: it does This item is from an earlier audit." in _text(_page(app, one))
    # the other part is asked alone
    assert _form(_page(app, two))["choices"] == {"answer1": ["accepted", "dismissed"]}


def test_an_unknown_record_is_not_found(demo_app) -> None:
    for eid in ("ev:none", "", "'; DROP TABLE messages"):
        resp = _get(demo_app, "/evidence", id=eid)
        assert resp.status == 404 and "This link does not open a record" in resp.body.decode()


# ---------------------------------------------------------------- previous, next, and the log


def test_previous_and_next_step_through_the_claims_records_in_time_order(app, conn) -> None:
    eid = _items(conn, "C03", M946)[0]
    seen, page = [], _page(app, eid)
    assert "Record 1 of 12" in _text(page) and "aria-label='Previous record'" not in page
    while True:
        seen.append(_text(_fact(page, "In the file")).split("Record id ")[1].split()[0])
        step = re.search(r"<a [^>]*href='(\?id=[^']+to=next)'", page)
        if step is None:
            break
        resp = _get(app, "/evidence", **dict(parse_qsl(html.unescape(step[1])[1:])))
        assert resp.status == 303
        eid = unquote(resp.header("Location").split("id=", 1)[1])
        page = _page(app, eid)
    marks = ",".join("?" * len(seen))
    times = dict(conn.execute(f"SELECT id, ts_utc FROM messages WHERE id IN ({marks})", seen))  # noqa: S608
    assert len(seen) == len(set(seen)) == 12 and seen == sorted(seen, key=times.get)
    assert "Record 12 of 12" in _text(page) and "aria-label='Previous record'" in page
    # at the end, and for a record the claim's rules do not read, there is nowhere to go
    for stays in (eid, _items(conn, "C05", M947)[0]):
        there = _get(app, "/evidence", id=stays, to="next").header("Location")
        assert there.endswith("?id=" + quote(stays, safe=""))


def test_opening_a_record_logs_that_record_alone(app, conn) -> None:
    """The log says which records the examiner was shown: the page names no other it did not
    draw, and stepping to the next is one view of the next."""
    eid = _items(conn, "C03", M946)[0]

    def views() -> list[dict]:
        rows = conn.execute("SELECT payload_json FROM audit_log WHERE action = ?", (activity.VIEW,))
        return [p for (x,) in rows if (p := json.loads(x))["page"] == "/evidence"]

    before = len(views())
    _page(app, eid)
    (view,) = views()[before:]
    assert (view["id"], view["record_id"]) == (eid, M946) and "listed" not in view
    there = _get(app, "/evidence", id=eid, to="next").header("Location")
    assert len(views()) == before + 1  # the step itself opens no page
    _page(app, unquote(there.split("id=", 1)[1]))
    assert [v["record_id"] for v in views()[before:]] == [M946, M947]


def test_what_the_document_does_with_the_messages_is_read_once(app, conn, monkeypatch) -> None:
    """It reads every message of the case, so it is kept until the audit log names a change it
    could rest on, and dropped when a case locks: nothing of a locked case stays in memory."""
    reads: list[int] = []
    real = record_page.selection_audit
    monkeypatch.setattr(record_page, "selection_audit", lambda c: (reads.append(1), real(c))[1])
    record_page._KEPT.clear()
    eid = _items(conn, "C05", M948)[0]
    _page(app, eid)
    _send(app, eid, answer1="accepted", answer2="accepted", reason=READ)
    _page(app, eid)
    assert len(reads) == 1  # a view and a decision change no message
    with conn:
        audit_log.append(conn, datetime.now(UTC), "system", "import.source", {"n": 1})
    _page(app, eid)
    assert len(reads) == 2
    encryption.lock(app.case.db)
    assert not record_page._KEPT

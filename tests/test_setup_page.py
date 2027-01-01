"""Set up and run, step by step (ui/setup_page.py, 2026-12-25): what each step says while the case
still lacks something, what its one button records, and what a refused form comes back with.

Synthetic case01. A proposal's claims are written straight into the database, as a proposal stores
them; no model runs. What stays in view on the page is in test_read_more_setup.py, the claims'
own rules are in test_start_case.py, and the choice of the AI is in test_cloud.py."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.casework import cases, jobs
from core.casework import cloud as cloud_policy
from core.claims.propose import PROPOSE_ACTION
from core.contracts import ClaimStatus, ClaimType
from core.db import connect
from core.llm import cloud
from core.review import audit_log
from core.zones import given_zones
from eval.synthetic import govdocs
from eval.synthetic.variants import excel
from tests.test_read_more_setup import at_work, beside, chosen, drawn, having, in_view, opened
from tests.test_start_case import (  # noqa: F401 - inputs is a fixture
    HOST,
    PORT,
    Supports,
    _make_case,
    answer_zones,
    components_for,
    extractor_for,
    get,
    inputs,
    item,
    message,
    post,
    send_file,
    wait,
    words,
)
from ui import setup_run
from ui import standing as S
from ui.app import App, Request
from ui.setup_case import OPEN, Model, at

KEY = "sk-ant-test-0123456789abcdef"
FOUR = ("Leader", "deleted")  # two of the words the app never prints as its own


@pytest.fixture(scope="module")
def made(tmp_path_factory, inputs) -> Path:  # noqa: F811
    """A cases folder with one case in it: the document and two phone reports, each phone's time
    zone answered, and its AI on this computer."""
    home = tmp_path_factory.mktemp("made") / "cases"
    app = App(home=home, port=PORT, model_check=None)
    _make_case(app, inputs)
    answer_zones(app)
    return home


@pytest.fixture
def app(made, tmp_path, monkeypatch) -> App:
    """A copy of that case, opened by its examiner."""
    monkeypatch.delenv(cloud.KEY_ENV, raising=False)
    home = tmp_path / "cases"
    shutil.copytree(made, home)
    app = App(home=home, port=PORT, extractor_for=extractor_for, model_check=None,
              cloud_config=tmp_path / "cloud.json")  # fmt: skip
    post(app, "/expert", name="Test Expert")
    app.open_case(cases.list_cases(home)[0])
    return app


@pytest.fixture
def conn(app):  # noqa: ANN201
    c = connect(app.case.db)
    yield c
    c.close()


def fresh(tmp_path: Path, name: str = "Test Expert") -> App:
    """The app with one empty case."""
    app = App(home=tmp_path / "cases", port=PORT, model_check=None,
              cloud_config=tmp_path / "cloud.json")  # fmt: skip
    post(app, "/expert", name="Test Expert")
    post(app, "/case/new", name="Fresh case")
    app.expert = name or None
    return app


def step(app: App, name: str = "", **query: str) -> str:
    """The page with this step open; with no name, the one the case needs next."""
    r = get(app, "/setup", open=name, **query)
    assert r.status == 200, r.text[:300]
    return r.text


def state(page: str) -> str:
    """The line under the title: which step is open, and what it waits for."""
    line = page.split("<div class='k-state", 1)[1].partition(">")[2]
    return words(re.split(r"<small|</p>", line, maxsplit=1)[0])


def solid(page: str) -> list[str]:
    """The page's solid buttons and links, by what they say."""
    button = r"<(?:button|a) [^>]*class='(?:button )?primary'[^>]*>(.*?)</(?:button|a)>"
    return [words(m) for m in re.findall(button, page.split("<main", 1)[1], re.S)]


def forms(page: str, action: str) -> list[dict[str, str]]:
    """The hidden fields of each form that goes to this address, as a browser would send them."""
    out = []
    for form in re.findall(rf'<form [^>]*action="{action}".*?</form>', page, re.S):
        fields = re.findall(r"""name=["']([^"']+)["'] value=["']([^"']*)["']""", form)
        out.append({k: html.unescape(v) for k, v in fields})
    return out


def press(app: App, page: str, action: str, nth: int = 0, **typed: str) -> str:
    """Send a form as the page draws it, with what was typed. Returns where the answer leads."""
    r = post(app, action, **{**forms(page, action)[nth], **typed})
    assert r.status == 303
    return r.header("Location")


def follow(app: App, location: str) -> str:
    """The page a form leads to."""
    path, _, rest = location.partition("#")[0].partition("?")
    query = dict(p.split("=", 1) for p in rest.split("&") if p)
    r = get(app, path, **{k: html.unescape(v).replace("%3A", ":") for k, v in query.items()})
    assert r.status == 200, r.text[:300]
    return r.text


def said(page: str) -> str:
    """The line at the top that answers a form."""
    m = re.search(r'<div class="flash toast[^"]*" role="status">(.*?)</div>', page, re.S)
    return words(m[1]) if m else ""


def paragraph(conn: sqlite3.Connection, label: str) -> str:
    return conn.execute(
        "SELECT id FROM govdoc_paragraphs WHERE label = ? ORDER BY id", (label,)
    ).fetchone()[0]


def propose(conn: sqlite3.Connection, *each: tuple[str, str, str], sha: str = "f" * 64) -> list:
    """Claims as a proposal stores them: each a paragraph's number, a type and the words. sha: the
    model's, or "api:..." for the cloud model."""
    with conn:
        run = f"mr:claims-{sha[:12]}"
        conn.execute(
            "INSERT OR IGNORE INTO model_runs (id, purpose, model_name, model_sha256,"
            " prompt_version, prompt_sha256, params_json, seed, started_at_utc)"
            " VALUES (?, 'claims', 'test-claims', ?, 'v', 's', '{}', 0, '2026-12-25T10:00:00Z')",
            (run, sha),
        )
        out = []
        for label, kind, text in each:
            pid = paragraph(conn, label)
            n = conn.execute("SELECT COUNT(*) FROM claims WHERE paragraph_id = ?", (pid,))
            out.append(f"claim:{pid}:{n.fetchone()[0] + 1}")
            conn.execute(
                "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
                " VALUES (?, ?, ?, ?, 'proposed', ?)",
                (out[-1], pid, text, kind, run),
            )
    return out


def statuses(conn: sqlite3.Connection) -> dict[str, str]:
    return dict(conn.execute("SELECT id, status FROM claims"))


def logged(conn: sqlite3.Connection, action: str) -> list[tuple[str, dict]]:
    return [
        (who, json.loads(p))
        for who, p in conn.execute(
            "SELECT actor, payload_json FROM audit_log WHERE action = ? ORDER BY seq", (action,)
        )
    ]


# ---------------------------------------------------------------- a new case


def test_the_name_comes_before_every_step_and_its_button_is_the_solid_one(tmp_path):
    """Everything here is recorded under the examiner's name. The steps can be read before it is
    given; no other button is the page's main one, and nothing half typed is reloaded away."""
    app = fresh(tmp_path, name="")
    for name in ("", *OPEN.values()):
        page = step(app, name)
        assert state(page) == "Before anything else: enter your name"
        assert solid(page) == ["Continue"], name
    app.jobs.current = jobs.Job("model_check", app.case.db)
    assert "http-equiv='refresh'" not in step(app)
    app.jobs.current = None
    # a form sent before the name is refused, and is there to send again once it is given
    post(app, "/cloud/case", mode="local", csam="1", next="/setup?open=model")
    page = step(app, "model")
    assert said(page).startswith("Not recorded: ")
    post(app, "/expert", name="Test Expert", next="/setup")
    page = step(app, "model")
    assert "name='csam' value='1' checked" in page and "value='local' checked" in page


def test_a_step_that_waits_for_another_says_which_and_leads_there(tmp_path):
    app = fresh(tmp_path)
    for name, line, way in (
        ("claims", "Step 3 of 5: import the government's document first", at(S.FILES)),
        ("owners", "Step 4 of 5: import a phone report first", at(S.FILES)),
        ("run", "Step 5 of 5: not ready yet", at(S.FILES)),
    ):
        page = step(app, name)
        assert state(page) == line
        assert f"<a class='button primary' href='{way}'>" in opened(page)
        assert "<form" not in opened(page)  # nothing to send that could only be refused


def test_what_stops_the_audit_is_listed_step_by_step(app, conn, tmp_path):
    def todo(app: App) -> list[tuple[str, str]]:
        rows = opened(step(app, "run")).split("su-todo'>", 1)[1].split("</ul>", 1)[0]
        return [(way, words(said)) for way, said in re.findall(r"<a href='(.*?)'>(.*?)</a>", rows)]

    files, ai, claims, owners = (at(n) for n in (S.FILES, S.AI, S.CLAIMS, S.PHONES))
    find = "Find the claims: the AI proposes them, or you add your own."
    assert todo(fresh(tmp_path / "new")) == [
        (files, "Import the government document."),
        (files, "Import at least one phone report."),
        (ai, "Choose where the AI runs: in the cloud, or on this computer."),
        (claims, find),
    ]
    # who used each phone can wait: an audit runs without it, once the examiner accepts that
    first, (way, who) = todo(app)
    assert first == (claims, find) and way == owners
    assert who.startswith("Say who used each phone: ")
    assert who.endswith(" The audit can also run without it.")
    propose(conn, ("4", "identity", GARAGE))
    assert todo(app)[0] == (claims, "Check the claims: 1 still needs your decision.")
    propose(conn, ("4", "identity", GARAGE))
    assert todo(app)[0] == (claims, "Check the claims: 2 still need your decision.")


def test_the_files_step_asks_for_what_is_still_missing(tmp_path, inputs):  # noqa: F811
    app = fresh(tmp_path)
    page = step(app)
    assert state(page) == "Step 1 of 5: add the files"
    assert solid(page) == ["Import the document"]  # one main button of the two
    assert "your original files are not changed" in page

    send_file(app, inputs["affidavit"], "govdoc")
    assert re.fullmatch(r"Imported affidavit\.pdf: 17 paragraphs\..* Next: a phone report\.",
                        message(app))  # fmt: skip
    page = step(app)
    assert state(page) == "Step 1 of 5: add at least one phone report"
    assert solid(page) == ["Import the report"]
    more = opened(page).split("<details", 2)[2]  # the first fold is the document's own
    assert "Add another government document" in more and "value='govdoc'" in more

    other = fresh(tmp_path / "other")
    send_file(other, inputs["item1"], "report")
    page = step(other)
    assert state(page) == "Step 1 of 5: add the government's document"
    assert solid(page) == ["Import the document"]
    assert "1 phone report, no document yet" in words(beside(step(other, "run")))

    send_file(app, inputs["item1"], "report")
    page = step(app, "files")
    assert state(page) == "Step 1 of 5: answer the question about the phone's time zone"
    assert solid(page) == [] and "Go to step 2: where the AI runs" in words(page)
    answer_zones(app)
    page = step(app, "files")
    assert state(page) == "Step 1 of 5: the document and 1 phone report are in"
    assert solid(page) == ["That is every file: go to step 2"]


@pytest.mark.parametrize(
    ("name", "kind", "says"),
    [
        ("notes.pdf", "govdoc", "It is not a PDF, or it is damaged or locked with a password. "
         "Choose the document itself, or save it again without a password."),
        ("phone.xlsx", "report", "It is not an Excel workbook, or it is damaged or locked with a "
         "password. Choose the phone's own report, or export it again without a password."),
    ],
)  # fmt: skip
def test_a_file_mabillon_cannot_open_is_said_at_its_field(tmp_path, name, kind, says):
    app = fresh(tmp_path)
    bad = tmp_path / name
    bad.write_bytes(b"not what its name says")
    assert send_file(app, bad, kind).header("Location") == "/setup?open=files#files"
    page = step(app, "files")
    field = {"govdoc": "document", "report": "report"}[kind]
    assert said(page) == f"Not added: Mabillon cannot open {name}. See why"
    assert f'<a href="/setup?open=files#{field}">See why</a>' in page and f"id='{field}'" in page
    why = words(page.split(f"id='why-{field}'>", 1)[1].split("</div>", 1)[0])
    assert why == f"Mabillon cannot open {name}. Nothing was added to the case. {says}"
    assert not list(app.case.inputs.iterdir())
    assert f"id='why-{field}'" not in step(app, "files")  # said once


# ---------------------------------------------------------------- where the AI runs


@pytest.mark.parametrize(
    ("form", "field", "why"),
    [
        ({}, "where", "Choose where this case's AI runs: in the cloud or on this computer."),
        ({"mode": "fast"}, "statement", "The cloud needs your statement: tick it if all of it is "
         "true for this case, or choose on this computer."),
        ({"mode": "fast", "allowed": "1", "api_key": ""}, "aikey", "The cloud needs an AI key: "
         "paste it, or choose on this computer."),
        ({"mode": "fast", "allowed": "1", "api_key": "sk-ant wrong"}, "aikey", "This is not an "
         "Anthropic key. A key starts with sk-ant- and has no spaces. Paste it again."),
        ({"mode": "fast", "allowed": "1", "csam": "1", "api_key": KEY}, "where", "never uses "
         "cloud AI: choose on this computer."),
    ],
)  # fmt: skip
def test_step_2_says_what_is_wrong_at_the_field_and_saves_nothing(tmp_path, form, field, why):
    app = fresh(tmp_path)
    r = post(app, "/cloud/case", **form, next="/setup?open=model", then="/setup?open=claims")
    assert r.header("Location") == "/setup?open=model"  # it stays, whatever it would lead to
    page = step(app, "model")
    assert said(page).startswith("Not recorded: ")
    # the line at the top leads to the field, which says it again
    assert f'<a href="/setup?open=model#{field}">' in page and page.count(f"id='{field}'") == 1
    before, wrong = page.split(f"id='{field}'", 1)[1].split("class='k-err'", 1)
    assert not re.search(r"id='(?:where|statement|aikey)'", before)  # right under this field
    assert why in words(wrong.split("</p>", 1)[0].partition(">")[2])
    # filled in as it was, the key never
    assert ("value='fast' checked" in page) == (form.get("mode") == "fast")
    assert ("name='allowed' value='1' checked" in page) == (form.get("allowed") == "1")
    assert ("name='csam' value='1' checked" in page) == (form.get("csam") == "1")
    if form.get("api_key"):
        assert form["api_key"] not in page
    assert logged(connect(app.case.db), cloud_policy.ACTION) == []
    assert not (tmp_path / "cloud.json").exists()
    assert "k-err" not in opened(step(app, "model"))  # said once


def test_saving_step_2_goes_on_to_the_step_the_case_needs_next(app):
    page = step(app, "model")
    assert solid(page) == ["Save and go to step 3"]
    assert press(app, page, "/cloud/case", mode="local") == "/setup?open=claims"
    assert message(app) == "No change: this case uses the AI on this computer."
    assert press(app, page, "/cloud/case", mode="fast", allowed="1", api_key=KEY) == (
        "/setup?open=claims"
    )
    assert message(app).startswith("Saved: this case uses Claude, in the cloud.")


# ---------------------------------------------------------------- claims: a proposal


def test_a_proposal_at_work_says_who_reads_and_how_far(app, conn):
    page = drawn(app, "", having(job=at_work("propose", 5, 17)))
    assert state(page) == "Step 3 of 5: the AI on this computer is reading the document"
    assert "5 of 17 paragraphs read" in words(opened(page))
    assert "<progress class='su-bar' max='17' value='5'" in page
    assert "Meanwhile, say who used each phone" in page
    assert "See the claims so far" not in page  # none yet
    (cid,) = propose(conn, ("4", "communication", "Something."))
    page = drawn(app, "", having(job=at_work("propose", 5, 17)))
    way = re.search(r"<a href='([^']+)'>See the claims so far</a>", page)
    assert way is not None
    # the claims so far stand still: there is a field to type in
    page = drawn(app, "claims", having(job=at_work("propose", 5, 17)), para=paragraph(conn, "4"))
    assert "http-equiv='refresh'" not in page and f"<li id='claim-{cid}'>" in page
    assert "is still reading the document: 5 of 17 paragraphs read." in words(page)
    page = drawn(app, "", chosen(allowed=True, job=at_work("propose", 0, 1)))
    assert state(page) == "Step 3 of 5: Claude is reading the document"
    assert "0 of 1 paragraph read" in words(opened(page))


@pytest.mark.parametrize(
    ("sha", "who"), [("api:claude-opus-5-5", "Claude proposed"), ("f" * 64, "The AI proposed")]
)
def test_a_claim_says_who_proposed_it(app, conn, sha, who):
    propose(conn, ("4", "identity", "One."), ("4", "identity", "Two."), sha=sha)
    assert f"<h2>{who} 2 claims</h2>" in step(app)
    post(app, "/claim/add", paragraph=paragraph(conn, "4"), id="Mine", type="event", text="Three.")
    assert f"<h2>{who} 2 claims, 1 added by hand</h2>" in step(app)


def test_a_claim_of_any_kind_says_what_its_kind_means(app, conn):
    propose(conn, *(("4", kind.value, "Something.") for kind in ClaimType))
    page = words(step(app))
    for kind in ClaimType:
        assert re.search(rf"\b{kind.value.replace('_', ' ')}: [a-z]+ [a-z]+", page), kind


def test_a_proposal_that_found_nothing_says_so_once_and_names_no_one_wrongly(app, conn):
    """The case may have been given another AI since, so the note does not say which one read."""
    app.extractor_for = lambda c: __import__("core.claims.extract", fromlist=["create"]).create(
        c, model=_Says('{"claims": []}')
    )
    post(app, "/claims/propose", next="/setup?open=claims")
    wait(app.jobs.current)
    said_ = "The AI on this computer read 17 paragraphs and proposed no claim that passed its"
    assert said_ in message(app) and message(app) == ""
    page = step(app, "claims")
    assert "The AI read 17 paragraphs and proposed no claim that passed its checks." in words(page)
    assert "Propose claims with the AI on this computer</button>" in page


def test_a_proposal_that_stopped_before_it_found_a_claim_says_how_far_it_read(app, conn):
    from core.audit._llm_json import ModelUnavailable
    from core.claims.extract import create
    from core.llm.runtime import FakeModel

    asked: list[str] = []

    def respond(prompt: str) -> str:
        asked.append(prompt)
        if len(asked) > 3:
            raise ModelUnavailable("the model file is gone")
        return '{"claims": []}'

    app.extractor_for = lambda c: create(c, model=FakeModel(name="fake-claims", respond=respond))
    post(app, "/claims/propose", next="/setup?open=claims")
    wait(app.jobs.current)
    assert message(app) == "Claim proposal stopped after 3 paragraphs: the model file is gone."
    page = step(app, "claims")
    said_ = "The AI read 3 of 17 paragraphs and proposed no claim that passed its checks."
    assert said_ in words(in_view(page)) and "14 paragraphs not read" in words(page)
    assert "Propose claims with the AI on this computer</button>" in page


def _Says(answer: str):  # noqa: ANN202, N802
    from core.llm.runtime import FakeModel

    return FakeModel(name="fake-claims", respond=lambda _prompt: answer)


# ---------------------------------------------------------------- claims: one paragraph at a time

GARAGE = 'Item 1 contains a contact named "Marc Garage".'


def _three(conn: sqlite3.Connection) -> tuple[list[str], str, str]:
    """Two claims in one paragraph and one in a later one, each in the paragraph's own words."""
    rows = conn.execute("SELECT label, text FROM govdoc_paragraphs WHERE label != ''")
    text = {label: said.split()[1:] for label, said in rows}  # without its printed number
    a, b = [label for label in text if len(text[label]) > 20][:2]
    each = (a, text[a][:8]), (a, text[a][-8:]), (b, text[b][:8])
    return propose(conn, *((label, "event", " ".join(said)) for label, said in each)), a, b


def test_a_paragraph_is_accepted_in_one_press_and_the_next_one_opens(app, conn):
    (one, two, three), a, b = _three(conn)
    page = step(app)
    assert state(page) == "Step 3 of 5: check the claims"
    assert "<small class='su-count'>0 of 3 decided</small>" in page
    assert solid(page) == [f"Accept these 2, go to paragraph {b}"]
    to = press(app, page, "/claims/accept")
    page = follow(app, to)
    # recorded: these two, each on its own, under the examiner's name
    assert statuses(conn) == {one: "accepted", two: "accepted", three: "proposed"}
    assert [(who, p["claim_id"]) for who, p in logged(conn, "claim.status")] == [
        ("expert:Test Expert", one), ("expert:Test Expert", two),
    ]  # fmt: skip
    assert audit_log.verify_chain(conn)
    # the next paragraph is open, and the answer leads back to the one before
    assert f", paragraph {b}, as printed</h2>" in page
    assert said(page) == f"Paragraph {a}: 2 claims accepted. Go back"
    back = re.search(r'role="status">.*?<a href="([^"]+)">Go back</a>', page)
    assert back is not None and f"<li id='claim-{one}'>" in follow(app, html.unescape(back[1]))
    # the last one: the step is finished, and says what comes next
    assert "<small class='su-count'>2 of 3 decided</small>" in page
    assert solid(page) == ["Accept this claim and finish"]
    to = press(app, page, "/claims/accept")
    assert to == "/setup?open=claims"
    page = follow(app, to)
    assert state(page) == "Step 3 of 5: all 3 claims are accepted"
    assert solid(page) == ["Go to step 4: who used each phone"]


def test_a_claim_to_decide_on_its_own_keeps_the_examiner_with_its_paragraph(app, conn):
    """A claim that names no record of its own is never accepted with others
    (core/claims/left_out.py): its own button does it, beside the reason."""
    (one, two, three), a, b = _three(conn)
    (held,) = propose(conn, (a, "timing", "PETROV's text to REYES was sent on March 7, 2026."))
    page = step(app)
    (form,) = forms(page, "/claims/accept")
    assert form["claims"] == f"{one},{two}" and "then" not in form
    assert solid(page) == ["Accept the other 2"]
    why = words(item(page, f"claim-{held}"))
    assert "It does not say which message, call or other record it means." in why
    page = follow(app, press(app, page, "/claims/accept"))
    assert statuses(conn)[held] == "proposed" and f"<li id='claim-{held}'>" in page
    # now it is the paragraph's last, so its button leads on
    alone = re.search(r"<button type='submit'>(Accept [^<]*(?:<[^>]+>[^<]*)*?)</button>",
                      item(page, f"claim-{held}").split("class=\"su-alone\"", 1)[1])  # fmt: skip
    assert alone is not None and words(alone[1]).endswith(f"as written, go to paragraph {b}")
    n = next(i for i, f in enumerate(forms(page, "/claim/edit")) if "then" in f)
    page = follow(app, press(app, page, "/claim/edit", n))
    assert statuses(conn)[held] == "accepted" and f"<li id='claim-{three}'>" in page
    assert said(page).endswith(" is accepted. Go back")


def test_a_held_claim_sent_with_others_is_left_and_named(app, conn):
    """Whatever a form lists, the rule is the server's: such a claim waits for its own button."""
    (one, two, _three_), a, _b = _three(conn)
    (held,) = propose(conn, (a, "timing", "PETROV's text to REYES was sent on March 7, 2026."))
    pid = paragraph(conn, a)
    post(app, "/claims/accept", paragraph=pid, claims=f"{one},{held},{two}", next="/setup")
    assert message(app) == (
        f"Paragraph {a}: 2 claims accepted. Decide \u00b6{a}.3 one by one. Go back"
    )
    assert statuses(conn)[held] == "proposed" and len(logged(conn, "claim.status")) == 2


def test_a_press_on_a_page_that_is_out_of_date_records_nothing_new(app, conn):
    (one, two, three), a, b = _three(conn)
    pid = paragraph(conn, a)
    old = step(app)

    def refused(**form: str) -> str:
        before = (statuses(conn), len(logged(conn, "claim.status")))
        post(app, "/claims/accept", next=f"/setup?open=claims&para={pid}", **form)
        assert (statuses(conn), len(logged(conn, "claim.status"))) == before
        return message(app)

    assert "this case has no such paragraph" in refused(paragraph="para:none", claims=one)
    # a claim of another paragraph was not read beside this one
    assert "none of these claims is still waiting" in refused(paragraph=pid, claims=three)
    (held,) = propose(conn, (a, "timing", "PETROV's text to REYES was sent on March 7, 2026."))
    assert "one by one" in refused(paragraph=pid, claims=held)
    app.jobs.current = jobs.Job("audit", app.case.db)
    assert "wait until the audit finishes" in refused(paragraph=pid, claims=f"{one},{two}")
    app.jobs.current = None
    # another tab removed one meanwhile: only the one still waiting is accepted, and it is said
    post(app, "/claim/edit", claim=one, status="removed")
    press(app, old, "/claims/accept")
    assert message(app).startswith(f"Paragraph {a}: 1 claim accepted.")
    assert statuses(conn) == {one: "removed", two: "accepted", three: "proposed", held: "proposed"}
    assert "none of these claims is still waiting" in refused(paragraph=pid, claims=f"{one},{two}")


@pytest.mark.parametrize(
    "then", ["https://example.com/setup", "//example.com/setup", "/claims", "setup", ""]
)
def test_an_accepted_form_only_ever_leads_on_inside_set_up(app, conn, then):
    (one, _two, _three_), a, _b = _three(conn)
    here = f"/setup?open=claims&para={paragraph(conn, a)}"
    r = post(app, "/claims/accept", paragraph=paragraph(conn, a), claims=one, next=here, then=then)
    assert r.header("Location") == here


def test_one_claim_or_none_left_reads_as_one_or_none(app, conn):
    (one,) = propose(conn, ("4", "identity", GARAGE))
    page = step(app, "claims")
    assert "id='claims-table'" not in page  # one claim has no order
    press(app, page, "/claims/accept")
    page = step(app, "claims")
    assert state(page) == "Step 3 of 5: the claim is accepted"
    assert "1 accepted, none removed" in words(beside(step(app, "owners")))
    post(app, "/claim/edit", claim=one, status="removed")
    page = step(app, "claims")
    assert state(page) == "Step 3 of 5: no claim is left to audit"
    assert ">Put back" in page  # on the page itself: there is no list to look in
    assert "Start the audit" not in step(app, "run")


# ---------------------------------------------------------------- who used each phone


def test_every_phone_is_named_in_one_press(app, conn):
    propose(conn, ("4", "identity", "PETROV used Item 1."), ("4", "identity", "PETROV wrote."))
    page = step(app, "owners")
    assert state(page) == "Step 4 of 5: say who used each phone"
    assert "PETROV (2 claims)" in words(page)  # how the claims write the name
    both = {"person.dev:item1": " Daniel  Petrov ", "person.dev:item2": "Marcus Reyes"}
    to = press(app, page, "/stipulate", **both)
    assert to == "/setup?open=claims"  # the first step that still needs the examiner
    assert message(app) == (
        "Saved. PETROV in 2 claims is Daniel Petrov. No claim uses the name Marcus Reyes."
    )
    stated = conn.execute(
        "SELECT s.subject_id, p.name, s.status, s.decided_by FROM stipulations s JOIN persons p"
        " ON p.id = s.person_id ORDER BY 1"
    ).fetchall()
    who = ("confirmed", "expert:Test Expert")
    assert stated == [("dev:item1", "Daniel Petrov", *who), ("dev:item2", "Marcus Reyes", *who)]
    page = step(app, "owners")
    assert state(page) == "Step 4 of 5: both phones have a user"
    assert "Stipulated by Test Expert" in words(page)


def test_a_phone_left_empty_stays_without_a_user_and_a_refused_name_records_none(app, conn):
    page = step(app, "owners")
    both = {"person.dev:item1": "Daniel Petrov", "person.dev:item2": "?!"}
    assert press(app, page, "/stipulate", **both) == "/setup?open=owners"
    page = step(app, "owners")
    assert "Not recorded: enter the person's full name, in up to 120 characters" in said(page)
    assert conn.execute("SELECT COUNT(*) FROM stipulations").fetchone()[0] == 0  # neither
    assert "value='Daniel Petrov'" in page and "value='?!'" in page  # to correct
    press(app, page, "/stipulate", **{"person.dev:item1": "Daniel Petrov", "person.dev:item9": "X"})
    assert "this case has no such phone" in message(app)
    assert conn.execute("SELECT COUNT(*) FROM stipulations").fetchone()[0] == 0

    press(app, page, "/stipulate", **{"person.dev:item1": "Daniel Petrov", "person.dev:item2": ""})
    assert message(app) == "Saved. Daniel Petrov used the Apple iPhone 13."  # no claim yet
    page = step(app, "owners")
    assert state(page) == "Step 4 of 5: 1 phone has no user yet"
    # nothing typed records nothing, and says nothing of the kind (the form under the phones; the
    # first one is the named phone's own)
    assert press(app, page, "/stipulate", -1, **{"person.dev:item2": " "}) == "/setup?open=claims"
    assert message(app) == ""
    assert conn.execute("SELECT COUNT(*) FROM stipulations").fetchone()[0] == 1


def _no_zone(conn: sqlite3.Connection, *phones: str) -> None:
    """The reports of these phones record no time zone."""
    with conn:
        conn.executemany("UPDATE devices SET timezone = NULL WHERE id = ?", [(p,) for p in phones])


def test_a_time_zone_the_report_lacks_is_saved_with_the_names_in_one_press(app, conn):
    """Two buttons here would lose the names typed beside the one that is pressed."""
    _no_zone(conn, "dev:item1", "dev:item2")
    page = step(app, "owners")
    assert "Its times: no time zone recorded" in words(page)
    assert page.count("name='zone.dev:") == 2 and "/device/zone" not in page
    assert "Leave the name empty: checks on who sent a message" in words(page)
    given = {
        "person.dev:item1": "Daniel Petrov",
        "person.dev:item2": "",
        "zone.dev:item1": "America/New_York",
        "zone.dev:item2": " America/Chicago ",
    }
    assert press(app, page, "/stipulate", **given) == "/setup?open=claims"
    assert message(app) == (
        "Saved. Daniel Petrov used the Apple iPhone 13. Times on the Apple iPhone 13 are read in "
        "America/New_York. Times on the Samsung Galaxy S22 are read in America/Chicago."
    )
    assert {d: zone for d, (zone, _by, _at) in given_zones(conn).items()} == {
        "dev:item1": "America/New_York", "dev:item2": "America/Chicago",
    }  # fmt: skip
    # given ones are said with who gave them, and changed one at a time
    page = step(app, "owners")
    assert "Its times: America/Chicago, given by Test Expert" in words(page)
    assert "name='zone.dev:" not in page and len(forms(page, "/device/zone")) == 2
    press(app, page, "/stipulate", -1, **{"person.dev:item2": "Marcus Reyes"})
    assert len(logged(conn, "device.timezone")) == 2  # not given again
    # with every phone named there is no form of names: the zone has its own
    press(app, page, "/device/zone", zone="")
    assert message(app).startswith("Time zone cleared.")
    page = step(app, "owners")
    assert state(page) == "Step 4 of 5: both phones have a user"
    assert "Its times: no time zone recorded" in words(page)
    press(app, page, "/device/zone", zone="America/Denver")
    assert given_zones(conn)["dev:item1"][0] == "America/Denver"


def test_a_time_zone_sent_from_a_page_shown_before_its_phone_s_file_was_replaced_is_refused(
    app, conn
):
    """Grok on #405: each zone field sends the file its phone was shown from; once another file
    holds the phone's id, the zone is refused and nothing is logged, in one press or alone."""
    _no_zone(conn, "dev:item1", "dev:item2")
    page = step(app, "owners")

    def shown(page: str) -> dict[str, str]:  # sent with the form they name (form='who')
        return dict(re.findall(r"name='(file\.dev:[^']+)' value='([0-9a-f]*)' form='who'", page))

    assert len(shown(page)) == 2
    with conn:  # stands in for item1's file removed and another added under its name
        conn.execute("UPDATE sources SET sha256 = ? WHERE id = 'item1'", ("1" * 64,))
    typed = {"person.dev:item1": "", "zone.dev:item1": "America/New_York"}
    press(app, page, "/stipulate", **typed, **shown(page))
    assert "replaced since the page was shown" in message(app)
    assert logged(conn, "device.timezone") == []
    page = step(app, "owners")  # shown again: the file now in the case
    press(app, page, "/stipulate", **typed, **shown(page))
    assert given_zones(conn)["dev:item1"][0] == "America/New_York"
    page = step(app, "owners")
    with conn:
        conn.execute("UPDATE sources SET sha256 = ? WHERE id = 'item1'", ("2" * 64,))
    press(app, page, "/device/zone", zone="America/Denver")
    assert "replaced since the page was shown" in message(app)
    assert given_zones(conn)["dev:item1"][0] == "America/New_York"


@pytest.mark.parametrize("zone", ["EST", "America", "US/", "Nowhere/City", "../zone", "x" * 300])
def test_a_time_zone_that_names_no_place_is_said_at_its_field_and_records_nothing(app, conn, zone):
    _no_zone(conn, "dev:item1")
    page = step(app, "owners")
    typed = {"person.dev:item1": "Daniel Petrov", "person.dev:item2": "Marcus Reyes"}
    where = press(app, page, "/stipulate", **typed, **{"zone.dev:item1": zone})
    assert where == "/setup?open=owners"
    page = step(app, "owners")
    why = "nter the zone as a place name, such as America/New_York, not an abbreviation"
    assert said(page) == f"Not recorded: e{why} Go to the phone"
    way = re.search(r'<a href="/setup\?open=owners#([^"]+)">Go to the phone</a>', page)
    assert way is not None and page.count(f"id='{way[1]}'") == 1
    field = page.split("<label for='z-dev:item1'>", 1)[1].split("</section>", 1)[0]
    assert f"value='{zone}'" in field and f"E{why}." in words(field)
    assert all(f"value='{name}'" in page for name in typed.values())  # to send again
    assert conn.execute("SELECT COUNT(*) FROM stipulations").fetchone()[0] == 0
    assert logged(conn, "device.timezone") == []

    # the same in the form that changes one given before: it comes back open, and the zone stays
    post(app, "/device/zone", device="dev:item1", zone="America/Denver")
    page = step(app, "owners")
    press(app, page, "/device/zone", zone=zone)
    page = step(app, "owners")
    fold = page.split("<details class='su-more' open><summary>Change its time zone", 1)[1]
    fold = fold.split("</details>", 1)[0]
    assert f"value='{zone}'" in fold and f"E{why}." in words(fold)
    assert given_zones(conn)["dev:item1"][0] == "America/Denver"


def test_a_zone_for_a_phone_that_records_its_own_by_now_leaves_nothing_saved(app, conn):
    """A page left open while the phone's file was replaced: all of the form, or nothing."""
    _no_zone(conn, "dev:item1", "dev:item2")
    page = step(app, "owners")
    with conn:
        conn.execute("UPDATE devices SET timezone = 'America/Chicago' WHERE id = 'dev:item2'")
    given = {"zone.dev:item1": "America/New_York", "zone.dev:item2": "America/New_York"}
    press(app, page, "/stipulate", **given, **{"person.dev:item1": "Daniel Petrov"})
    assert logged(conn, "device.timezone") == logged(conn, "stipulation.confirm") == []
    page = step(app, "owners")
    assert said(page) == (
        "Not recorded: the report of the Samsung Galaxy S22 records its own time zone, so none "
        "can be given here. Nothing was saved. Go to the phone"
    )
    assert "value='Daniel Petrov'" in page and "value='America/New_York'" in page  # to send again
    assert "Its times: America/Chicago" in words(page)


def test_a_refused_second_name_comes_back_in_its_open_fold(app, conn):
    post(app, "/stipulate", device="dev:item1", person="Daniel Petrov")
    page = step(app, "owners")
    press(app, page, "/stipulate", person="??")  # the first form: the named phone's own
    page = step(app, "owners")
    fold = page.split("<details open><summary>Name someone else", 1)[1].split("</details>", 1)[0]
    assert "value='??'" in fold and "Enter the person's full name" in words(fold)
    assert "Daniel Petrov" in in_view(opened(page))  # still the phone's user
    assert "<details open>" not in step(app, "owners")  # said once


def test_a_users_withdrawal_leaves_the_field_and_says_whose_name_it_was(app, conn):
    post(app, "/stipulate", device="dev:item1", person="Daniel Petrov")
    page = step(app, "owners")
    assert "Name someone else<span class='vh'> for the " in page
    press(app, page, "/stipulation/withdraw")
    page = step(app, "owners")
    assert "You withdrew Daniel Petrov." in words(page)
    assert "name='person.dev:item1'" in page
    assert state(page) == "Step 4 of 5: say who used each phone"


def test_other_names_of_the_phones_are_saved_together_and_only_when_changed(app, conn):
    page = step(app, "owners")
    names = {"names.dev:item1": "TARGET PHONE, the  Bedroom Phone", "names.dev:item2": "PHONE 2"}
    press(app, page, "/device/names", **names)
    assert message(app).startswith("Saved TARGET PHONE, the Bedroom Phone, PHONE 2.")
    n = len(logged(conn, "device.names"))
    assert n == 2
    press(app, page, "/device/names", **names)
    assert message(app) == "No name was changed." and len(logged(conn, "device.names")) == n
    # a name moved from one to the other in one press: not refused for still being the first one's
    names = {"names.dev:item1": "TARGET PHONE", "names.dev:item2": "PHONE 2, the Bedroom Phone"}
    press(app, page, "/device/names", **names)
    page = step(app, "owners")
    assert "value='TARGET PHONE'" in page and "value='PHONE 2, the Bedroom Phone'" in page
    # both phones cannot have it: refused, said by the phone's name at its field, in the open fold
    press(app, page, "/device/names", **{**names, "names.dev:item1": "PHONE 2"})
    page = step(app, "owners")
    why = "PHONE 2 already names Samsung Galaxy S22 (SM-S901U)"
    assert said(page) == f"Not recorded: {why} Go to the names"
    fold = page.split("<details id='names' open>", 1)[1].split("</details>", 1)[0]
    first, second = fold.split("Also called: ")[1:]
    assert "value='PHONE 2'" in first and f"{why}." in words(first)
    assert "value='PHONE 2, the Bedroom Phone'" in second and "k-err" not in second
    page = step(app, "owners")
    assert "value='TARGET PHONE'" in page and "<details id='names' open>" not in page
    press(app, page, "/device/names", **{"names.dev:item1": "", "names.dev:item2": ""})
    page = step(app, "owners")
    assert said(page).startswith("Names cleared.")
    assert "Does the document call a phone something else, like TARGET PHONE?" in page


# ---------------------------------------------------------------- the audit


ALL_READY = tuple(cases.Ready(True, "", step=n) for n in ("files", "claims", "owners", "model"))
HERE = cloud_policy.CloudChoice(False, "On this computer")
CLAUDE = cloud_policy.CloudChoice(True, "Fast", cloud.CloudConfig("no-key"))
OTHER = cloud_policy.CloudChoice(True, "Fast", cloud.CloudConfig("no-key", model="claude-opus-9-9"))


def half(note: str = "", asked: cloud_policy.CloudChoice = HERE, done: str = "ab") -> dict:
    """A case whose audit of five claims stopped after these. It asked this AI."""
    attempt = {
        "manifest": dict.fromkeys(done, 1),
        "claim_order": list("abcde"),
        "note": note,
        "config": {"cloud": asked.record()},
    }
    return {"attempt": attempt, "ready": ALL_READY, "order": tuple("abcde")}


@pytest.mark.parametrize(
    ("note", "cloudy", "reads"),
    [
        ("stopped by expert:Test Expert after 2 of 5 claims", False,
         "You stopped the audit after 2 of 5 claims. Resume it:"),
        ("stopped by expert:Dana Reyes after 2 of 5 claims", False,
         "Dana Reyes stopped the audit after 2 of 5 claims. Resume it:"),
        ("the cloud model stopped answering: could not reach Anthropic (APITimeoutError)", True,
         "The audit paused after 2 of 5 claims: Claude stopped answering. The reason: could not "
         "reach Anthropic (APITimeoutError). Resume it:"),
        ("found still marked running when Mabillon started", False,
         "The audit stopped after 2 of 5 claims. Mabillon closed, or this computer shut down, "
         "while it ran. Resume it:"),
        ("stopped because the case closed after 2 of 5 claims", False,
         "The audit stopped after 2 of 5 claims. The case closed while it ran. Resume it:"),
        ("the disk is full", False,
         "The audit stopped after 2 of 5 claims. The reason: the disk is full. Resume it:"),
        ("", False, "The audit stopped after 2 of 5 claims. Resume it:"),
    ],
)  # fmt: skip
def test_a_stopped_audit_says_who_or_what_stopped_it_and_goes_on_from_there(
    app, note, cloudy, reads
):
    case = half(note, CLAUDE if cloudy else HERE)
    page = drawn(app, "", chosen(allowed=cloudy, **case))
    assert state(page) == "Step 5 of 5: go on with the audit"
    shown = words(opened(page))
    assert reads in shown and "expert:" not in shown
    assert solid(page) == ["Resume the audit"]
    # a case in the cloud can be moved here instead; one on this computer has nowhere to move
    assert ("Or have the whole case run on this computer: change it in step 2." in shown) == cloudy
    assert "Stopped after 2 of 5 claims" in words(beside(drawn(app, "claims", chosen(**case))))


@pytest.mark.parametrize(
    ("asked", "now", "moved", "button"),
    [
        (CLAUDE, HERE, "has moved to this computer since", "Start again on this computer"),
        (HERE, CLAUDE, "has moved to Claude since", "Start again with Claude"),
        (OTHER, CLAUDE, "uses another Claude model now", "Start again with Claude"),
    ],
)
def test_a_stopped_audit_starts_again_when_the_case_has_another_ai_by_then(
    app, asked, now, moved, button
):
    """One case never mixes two AIs, so nothing that the first one answered is used again."""
    here = {"allowed": now.use, "cloud": now}
    page = drawn(app, "", chosen(**here, **half(asked=asked)))
    assert state(page) == "Step 5 of 5: start the audit again"
    assert solid(page) == [button]
    shown = words(opened(page))
    assert (
        f"The audit stopped after 2 of 5 claims. This case {moved}, so the audit reads all 5 "
        "claims again: one case never mixes two AIs. Your decisions are kept, and they count where "
        "the two AIs agree."
    ) in shown
    assert "Rough estimate for 5 claims: " in shown and "claims left" not in shown
    assert "Resume" not in page
    none = words(opened(drawn(app, "", chosen(**here, **half(asked=asked, done="")))))
    assert (
        f"The audit stopped before its first claim was done. This case {moved}, so the audit reads "
        "all 5 claims: one case never mixes two AIs."
    ) in none


def stopped(app: App, **options: str) -> str:
    """Start the audit under these options, and stop it once its first claim is done. Returns its
    step."""
    build = components_for(Supports())

    def stops(conn, ai_review):  # noqa: ANN001, ANN202
        app.jobs.current.stop.set()
        return build(conn, ai_review)

    app.components_for = stops
    press(app, step(app, "run"), "/audit/start", owners_ok="1", **options)
    wait(app.jobs.current)
    return step(app, "run")


def test_a_resumed_audit_counts_the_claims_left_and_keeps_its_options(app, conn, tmp_path):
    one, two, three = propose(conn, *((n, "identity", GARAGE) for n in ("4", "5", "6")))
    for claim in (one, two, three):
        post(app, "/claim/edit", claim=claim, status="accepted")

    def takes() -> str:
        """The rough estimate, without its number."""
        page = step(app, "run")
        row = words(page.split("<dt>Rough estimate</dt>", 1)[1].split("</dd>", 1)[0])
        assert ("How the " in opened(page)) == ("every claim has its answers" not in row)
        return re.sub(r"^about \d+ min", "", row)

    page = stopped(app, label_all="1", no_challenge="1")
    shown = words(opened(page))
    assert "You stopped the audit after 1 of 3 claims. Resume it: finished claims reuse" in shown
    assert takes() == " for the 2 claims left, not measured on this computer"
    assert "Rough estimate for 2 claims: " in shown
    # it goes on under the options it was started with
    assert "Options for this run 3, 2 on" in shown
    on = re.findall(r"<input type='checkbox' name='(\w+)' value='1' checked form='start'>", page)
    assert on == ["label_all", "no_challenge"]
    # a second try, in another order, that stopped too: what either one finished has its answers
    app.case.save_settings(claim_order=[two, one, three])
    page = stopped(app)
    assert "Options for this run 3, all off" in words(page) and " checked form='start'" not in page
    assert takes() == " for the claim left, not measured on this computer"
    # a claim in new words is asked about again
    post(app, "/claim/edit", claim=one, status="edited", text=GARAGE + " It has a number.")
    assert takes() == " for the 2 claims left, not measured on this computer"
    for claim in (one, three):
        post(app, "/claim/edit", claim=claim, status="removed")
    assert takes() == ": every claim has its answers"
    # and so is every claim once there is another phone to search
    post(app, "/claim/edit", claim=three, status="accepted")
    assert takes() == " for the claim left, not measured on this computer"
    excel.write(tmp_path / "item3.xlsx", excel.sheets())
    send_file(app, tmp_path / "item3.xlsx", "report")
    assert takes() == ", not measured on this computer"
    assert "Rough estimate for 2 claims: " in words(step(app, "run"))


def test_a_name_saved_while_an_audit_is_stopped_counts_when_it_goes_on(app, conn):
    """The rules do not run alone over half an audit, so nothing here sends the examiner there."""
    for claim in propose(conn, ("4", "identity", GARAGE), ("5", "identity", GARAGE)):
        post(app, "/claim/edit", claim=claim, status="accepted")
    stopped(app)
    page = follow(app, press(app, step(app, "owners"), "/stipulate",
                             **{"person.dev:item1": "Daniel Petrov"}))  # fmt: skip
    assert said(page).endswith(" It applies when the audit goes on.")
    page = follow(app, press(app, step(app, "owners"), "/stipulation/withdraw"))
    assert said(page) == "Stipulation withdrawn. It applies when the audit goes on."


def test_running_the_audit_again_on_another_ai_says_when_the_decisions_count(app, conn):
    audited(app, conn)
    kept = "your evidence decisions are kept."
    assert f"{kept} To apply decisions you made since" in words(opened(step(app, "run")))
    page = words(opened(drawn(app, "run", chosen(allowed=True))))
    assert (
        f"{kept} This case has moved to Claude since, so they count where the two AIs agree. To "
        "apply decisions you made since"
    ) in page


def test_ready_to_start_is_said_only_when_the_button_would_start_it(app):
    ready = ALL_READY
    page = drawn(app, "run", having(ready=ready, order=("a", "b")))
    assert "Ready to start" in words(beside(page)) and solid(page) == ["Start the audit"]
    for kind in ("model_check", "propose"):
        page = drawn(app, "run", having(ready=ready, order=("a", "b"), job=at_work(kind)))
        assert "Ready to start" not in page and "/audit/start" not in page
        assert "You can start the audit when " in words(page)
    failed = Model("The model failed its check, just now.", ok=False)
    page = drawn(app, "run", having(ready=ready, order=("a",), model=failed))
    assert "Ready to start" not in page and "See what it found, in step 2" in page
    # without a phone's user it starts only once the examiner accepts what that means
    who = cases.Ready(False, "Say who used each phone.", acknowledge="owners_ok", step="owners")
    short = (*(r for r in ready if r.step != "owners"), who)
    page = drawn(app, "run", having(ready=short, order=("a",)))
    assert "Run without it: I accept that checks on who sent a message may come back" in words(page)
    assert "<input type='checkbox' name='owners_ok' value='1' form='start'>" in page
    assert "Do it in step 4</a>" in page


def test_every_step_is_locked_while_the_audit_runs(app, conn):
    propose(conn, ("4", "identity", GARAGE))
    post(app, "/claim/edit", claim=next(iter(statuses(conn))), status="accepted")
    post(app, "/stipulate", device="dev:item1", person="Daniel Petrov")
    busy = having(job=at_work("audit", 1, 2))
    page = drawn(app, "", busy)
    assert state(page) == "Step 5 of 5: the audit is running"
    assert "1 of 2 claims finished" in words(opened(page)) and solid(page) == ["See its progress"]
    assert "Review the claims that are done" in page
    shut = {n: "Locked while the audit runs" for n in ("model", "claims", "owners")}
    for name, why in ({"files": "You can add a file when the audit is done."} | shut).items():
        page = drawn(app, name, busy)
        assert "<form" not in opened(page), name
        assert why in words(opened(page)), name
        assert solid(page) == [], name  # nor a way on that would do nothing
        # a file is removed only before the first audit, so nothing says "when it is done"
        assert "You can remove" not in page
    # what is there can still be read
    assert "Daniel Petrov" in in_view(opened(drawn(app, "owners", busy)))
    assert "PETROV" in opened(drawn(app, "claims", busy))


def test_the_time_in_a_folds_title_agrees_with_its_verb():
    assert setup_run._long("about 27 min") == "27 minutes were"
    assert setup_run._long("about 1 min") == "minute was"
    assert setup_run._long("about 5 h 58 min") == "5 h 58 min were"


def test_the_cloud_models_name_reads_as_anthropic_writes_it():
    assert setup_run.model_name("claude-opus-5-5") == "Claude Opus 5.5"
    assert setup_run.model_name("claude-opus-5-5-20261001") == "Claude Opus 5.5"
    assert setup_run.model_name("something-else") == "something-else"


# ---------------------------------------------------------------- an audited case


@pytest.mark.parametrize(
    ("next_step", "counts", "line", "button"),
    [
        (S.REVIEW, {"waiting": 3}, "3 claims need you", "Review the next claim"),
        (S.REVIEW, {"waiting": 1}, "1 claim needs you", "Review the next claim"),
        (S.RERUN, {}, "The verdicts are out of date", "Re-run verdicts"),
        (S.CONFIRM, {"to_confirm": 2}, "2 verdicts wait for you to confirm them",
         "Confirm the next verdict"),
        (S.CONFIRM, {"to_confirm": 1}, "1 verdict waits for you to confirm it",
         "Confirm the next verdict"),
        (S.AUDIT, {"judged": 1}, "2 claims have no verdict yet", "Run the full audit again"),
        (S.AUDIT, {"judged": 3}, "The verdicts need a new audit", "Run the full audit again"),
        (S.AUDIT, {"judged": 3, "zones": 1}, "Results wait for your answer about a phone's time "
         "zone", "Go to the question"),
        (S.AUDIT, {"judged": 1, "zones": 2}, "Results wait for your answers about 2 phones' time "
         "zones", "Go to the questions"),
        (S.AUDIT, {"judged": 3, "zones": 1, "late": 1}, "A phone report was added since. Results "
         "wait for your answer about a phone's time zone", "Go to the question"),
        (S.AUDIT, {"judged": 3, "zones": 1, "proposed": 1}, "Results wait for your answer about a "
         "phone's time zone", "Go to the question"),
        (S.SAVE, {"judged": 3}, "Every verdict is confirmed", "Go to the report"),
        (S.SAVE, {"late": 2}, "2 phone reports were added since", "Run the full audit again"),
        (S.CLAIMS, {"judged": 3, "proposed": 1, "late": 1}, "1 proposed claim needs your decision",
         "Go to the claims"),
    ],
)  # fmt: skip
def test_an_audited_case_says_what_it_needs_now_with_one_button(next_step, counts, line, button):
    from types import SimpleNamespace

    from ui.pages import Page
    from ui.setup_page import _stands

    claim, asked = (
        SimpleNamespace(claim=SimpleNamespace(id="C1", status=ClaimStatus(status)))
        for status in ("accepted", "proposed")
    )
    phones = frozenset(f"dev:{n}" for n in range(counts.get("zones", 0)))
    asks = S.Standing(run=None, states=(), decided=(), zones=phones)
    st = SimpleNamespace(
        next_step=next_step, next_claim=claim, zones=asks.zones, zones_wait=asks.zones_wait,
        states=[claim] * 3 + [asked] * counts.get("proposed", 0),
        undecided=counts.get("proposed", 0),
        **{name: [claim] * counts.get(name, 0) for name in ("waiting", "to_confirm", "judged")},
    )  # fmt: skip
    case = SimpleNamespace(choice={"chosen": True}, late=range(counts.get("late", 0)))
    says, act = _stands(Page("t", "Test Expert"), case, st)
    assert says == f"This case is audited. {line}"
    assert re.findall(r"class='(?:button )?primary'[^>]*>([^<]+)<", act) == [button]


def audited(app: App, conn: sqlite3.Connection) -> str:
    """Audit the case, with one claim in it. Returns the claim."""
    app.components_for = components_for(Supports())
    (one,) = propose(conn, ("4", "identity", GARAGE))
    post(app, "/claim/edit", claim=one, status="accepted")
    press(app, step(app, "run"), "/audit/start", owners_ok="1")
    wait(app.jobs.current)
    return one


def test_a_job_that_ends_while_the_page_is_drawn_leaves_it_saying_one_thing(app, conn):
    """Asked twice, a page could say that the audit runs over a step that is finished, and stay."""
    audited(app, conn)

    class Ends(jobs.Job):
        asked = 0

        @property
        def running(self) -> bool:
            self.asked += 1
            return self.asked == 1

    app.jobs.current = Ends("audit", app.case.db, done=1, total=1)
    page = get(app, "/setup").text
    assert "Running: 1 of 1 claim finished" in words(page) and "http-equiv='refresh'" in page
    assert "This case is audited" not in page and "The audit is running" not in page


def test_an_audited_case_whose_claims_were_all_removed_says_so_and_leads_to_them(app, conn):
    one = audited(app, conn)
    page = step(app)
    assert "1 claim, in the last audit" in words(page)
    assert "Rough estimate for 1 claim: " in words(page)
    post(app, "/claim/edit", claim=one, status="edited", text=GARAGE + " It has a number.")
    assert "1 claim, 1 reworded since the audit" in words(step(app))
    post(app, "/claim/edit", claim=one, status="removed")
    page = step(app)
    assert state(page) == "This case is audited. Every claim was removed"
    assert solid(page) == ["Go to the claims"]
    row = words(page.split("<li id='claims'>", 1)[1].split("</li>", 1)[0])
    assert "No claim is left to audit" in row and "Done:" not in row
    assert "0 claims" not in words(page) and "Every verdict is confirmed" not in words(page)
    todo = opened(step(app, "run"))
    assert "Every claim was removed: put one back, or add your own." in words(todo)
    assert "/audit/start" not in todo


def test_a_phone_report_added_after_the_audit_asks_for_another_audit(app, conn, tmp_path):
    """No verdict rests on it, and the rules alone cannot change that. So nothing on the page says
    that the verdicts are up to date, and each step leads on to the audit."""
    audited(app, conn)
    page = words(step(app))
    assert "The verdicts are up to date." in page and "Up to date now" in page
    excel.write(tmp_path / "item3.xlsx", excel.sheets())
    page = follow(app, send_file(app, tmp_path / "item3.xlsx", "report").header("Location"))
    files = re.findall(r"<li class='su-got'>.*?</li>", page, re.S)
    late = "Added after the last audit: no verdict rests on it yet."
    assert [late in in_view(f) for f in files] == ["item3.xlsx" in f for f in files]
    assert solid(page) == ["That is every file: go to step 4"]
    assert "Audited before a phone report was added" in words(beside(page))
    page = step(app)
    assert state(page) == "This case is audited. A phone report was added since"
    assert solid(page) == ["Run the full audit again"]
    page = words(page)
    assert "A phone report was added after the audit, so no verdict rests on it" in page
    assert "The verdicts are out of date." in page and "Done: Run the audit" not in page
    assert "Only a full audit brings them up to date" in page and "Up to date now" not in page
    # who used it changes no verdict either, until the audit has read it
    there = press(app, step(app, "owners"), "/stipulate", **{"person.dev:item3": "Ana Ruiz"})
    assert there == at(S.AUDIT)
    page = follow(app, there)
    assert said(page) == "Saved. No claim uses the name Ana Ruiz. Run the audit again to apply it."
    assert ", and a phone report was added since. Running it again sends" in words(page)
    press(app, page, "/audit/start", owners_ok="1")
    wait(app.jobs.current)
    page = words(step(app))
    assert "was added" not in page and "The verdicts are up to date." in page


# ---------------------------------------------------------------- what nobody has looked at yet


def test_a_document_without_a_claim_is_named_until_someone_looks_for_one(app, conn, tmp_path):
    """A second document comes in when every claim of the first is accepted: the steps are all
    done, so the page has to say that nothing was taken from it."""
    (one,) = propose(conn, ("4", "identity", GARAGE))
    post(app, "/claim/edit", claim=one, status="accepted")
    assert "No claim yet" not in step(app, "run")
    police = govdocs.make_police_report(tmp_path / "police report.pdf")
    page = follow(app, send_file(app, police, "govdoc").header("Location"))
    assert solid(page) == ["That is every file: go to step 3"]
    assert "1 accepted, none removed No claim yet from police report.pdf" in words(beside(page))
    page = words(step(app, "run"))
    assert "No claim yet from police report.pdf. Go to step 3 first: a claim added" in page
    post(app, "/claims/propose", next="/setup")  # it is read, and holds no claim
    wait(app.jobs.current)
    assert "No claim yet" not in step(app, "run") + step(app, "files")


def test_the_paragraphs_a_stopped_proposal_did_not_reach_are_counted_beside_the_steps(app, conn):
    propose(conn, ("4", "identity", GARAGE), ("6", "identity", GARAGE))
    read = [paragraph(conn, n) for n in ("1", "2", "3", "4", "5", "6")]
    now = datetime.now(UTC)
    audit_log.append(conn, now, "model", PROPOSE_ACTION, {"paragraphs": read, "drops": []})
    conn.commit()
    page = step(app, "claims")
    assert "Not read yet: 10 paragraphs." in in_view(opened(page))  # its own step says which
    assert "not read yet" not in words(beside(page))
    page = step(app, "run")
    assert "0 of 2 decided 10 paragraphs not read yet" in words(beside(page))
    app.jobs.current = at_work("propose")
    app.jobs.current.db = app.case.db
    assert "not read yet" not in step(app, "owners")  # it is reading them now
    # nor are they among those that gave no claim, while it works or after it stopped
    so_far = "No claim came from 4 paragraphs: 1, 2, 3 and 5"
    assert so_far in words(step(app, "claims", claims="1"))
    app.jobs.current = None
    assert so_far in words(step(app, "claims", claims="1"))


def test_every_paragraph_gave_a_claim_is_said_only_when_every_one_was_read(app, conn):
    propose(conn, ("4", "identity", GARAGE), ("6", "identity", GARAGE))
    conn.execute("UPDATE claims SET status = 'accepted'")
    read = [paragraph(conn, "4"), paragraph(conn, "6")]
    now = datetime.now(UTC)
    audit_log.append(conn, now, "model", PROPOSE_ACTION, {"paragraphs": read, "drops": []})
    conn.commit()
    page = words(opened(step(app, "claims")))
    assert "Every paragraph read so far gave a claim" in page and "Not read yet: 14" in page
    with conn:  # a document of two paragraphs, both with a claim
        conn.execute("DELETE FROM govdoc_paragraphs WHERE id NOT IN (?, ?)", read)
    page = words(opened(step(app, "claims")))
    assert "Every paragraph gave a claim" in page and "Not read yet" not in page


def read_whole(conn, unread=(), once=()) -> None:  # noqa: ANN001
    """The log entry of a reading of the whole document (core/claims/whole/job.py)."""
    ids = [r[0] for r in conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY para_no")]
    why = {i: "unread: no answer that could be read" for i in unread}
    why |= {i: "read once only: the readings that check its claims gave no answer" for i in once}
    doc = {
        "claims": [],
        "ask": [{"paragraph_id": i, "words": "The words", "what": w} for i, w in why.items()],
        "apart": [],
        "unread": list(unread),
    }
    entry = {"paragraphs": ids, "drops": [], "whole_document": doc}
    audit_log.append(conn, datetime.now(UTC), "model", PROPOSE_ACTION, entry)
    conn.commit()


def test_a_request_that_failed_is_said_on_the_page_with_its_pages(app, conn):
    propose(conn, ("4", "identity", GARAGE), ("6", "identity", GARAGE))
    lost, once = paragraph(conn, "5"), paragraph(conn, "6")
    read_whole(conn, unread=[lost], once=[once])
    page_of = dict(conn.execute("SELECT id, page FROM govdoc_paragraphs"))
    page = in_view(opened(step(app, "claims")))
    assert "Not read yet: paragraph 5." in page
    assert f"No usable answer came for it. It is on page {page_of[lost]}." in page
    assert f"Read only once: paragraph 6. It is on page {page_of[once]}." in page
    assert "1 paragraph not read yet" in words(beside(step(app, "run")))


def test_the_step_says_the_claims_are_suggestions_and_some_can_be_missing(app, conn):
    start = words(step(app, "claims"))
    assert "suggests claims" in start and "It can miss some" in start
    assert "Read the document yourself" in start
    propose(conn, ("4", "identity", GARAGE))
    line = (
        "These are suggestions, and some can be missing: a sentence that gave one can hold more. "
        "Read the document yourself"
    )
    assert line in in_view(opened(step(app, "claims")))
    conn.execute("UPDATE claims SET status = 'accepted'")
    conn.commit()
    assert line in in_view(opened(step(app, "claims")))
    conn.execute("UPDATE claims SET model_run_id = NULL")  # each one typed by the examiner
    conn.commit()
    assert "These are suggestions" not in step(app, "claims")


# ---------------------------------------------------------------- the case's file


SECRETS = ("correct horse battery", "another long passphrase")


@pytest.mark.parametrize(
    ("form", "typed", "why"),
    [
        ("/case/encrypt", {"passphrase": SECRETS[0], "passphrase2": SECRETS[1]}, "do not match"),
        ("/case/encrypt", {"passphrase": "short", "passphrase2": "short"}, "at least 12"),
    ],
)
def test_a_refused_passphrase_form_says_why_and_comes_back_empty(app, form, typed, why):
    page = step(app, "encryption")
    assert press(app, page, form, **typed) == "/setup?open=encryption#encryption"
    page = step(app, "encryption")
    fold = page.split("<details id='encryption' open>", 1)[1].split("</details>", 1)[0]
    assert why in words(fold) and "class='k-err'" in fold
    for secret in {*typed.values()} - {"short"}:
        assert secret not in page
    assert all("value=" not in f for f in re.findall(r"<input type='password'[^>]*>", page))


def test_a_backup_that_cannot_be_made_there_says_so_and_keeps_the_folder(app, tmp_path):
    a_file = tmp_path / "a file"
    a_file.write_text("not a folder")
    places = [f"{a_file}/backups"]
    if os.name != "nt":  # Windows reads ~name as a folder beside your own, whoever it names
        places.append("~nobody-has-this-name/backups")
    for to in places:
        page = step(app, "backup")
        assert press(app, page, "/case/backup", to=to) == "/setup?open=backup#backup"
        page = step(app, "backup")
        assert said(page).startswith("Not recorded: Mabillon cannot make a folder there.")
        fold = page.split("<details id='backup' open>", 1)[1].split("</details>", 1)[0]
        why = "Mabillon cannot make a folder there. Check that the drive is connected, or choose"
        assert why in words(fold)
        assert f"value='{to}'" in fold  # to correct
    assert a_file.read_text() == "not a folder"
    press(app, step(app, "backup"), "/case/backup", to=str(tmp_path / "drive"))
    assert message(app).startswith("Backed up United States v. Petrov (synthetic) to ")
    assert len(list((tmp_path / "drive").iterdir())) == 1


# ---------------------------------------------------------------- names that are awkward to print


def test_markup_in_a_name_is_printed_as_it_is_written(app, conn):
    bad = "<b>&\"'x"
    with conn:
        conn.execute("UPDATE sources SET file_name = ? WHERE id = 'item1'", (f"{bad}.xlsx",))
        conn.execute("UPDATE govdocs SET title = ?", (bad,))
        conn.execute("UPDATE devices SET label = ? WHERE id = 'dev:item1'", (bad,))
    propose(conn, ("4", "identity", bad), ("7", "identity", bad))
    post(app, "/claim/add", paragraph=paragraph(conn, "4"), id="C-1", type="event", text=bad)
    post(app, "/stipulate", device="dev:item1", person=bad)
    post(app, "/device/names", **{"names.dev:item1": bad, "names.dev:item2": ""})
    post(app, "/case/backup", to=f"/dev/null/{bad}", next="/setup?open=backup")
    for name in ("backup", *OPEN.values(), ""):
        page = step(app, name, claims="1" if name == "claims" else "")
        assert bad not in page, name
        assert html.escape(bad) in page or name in ("model", "backup"), name


@pytest.mark.parametrize("word", FOUR)
def test_a_name_that_holds_one_of_the_four_words_never_withholds_set_up(app, conn, word, tmp_path):
    """The app never says these words itself, and refuses a page that does. A file, a person, an
    event, a claim or a folder may be called so: its name is printed as whose it is."""
    with conn:
        conn.execute("UPDATE sources SET file_name = ? WHERE id = 'item1'", (f"{word}.xlsx",))
        conn.execute("UPDATE govdocs SET title = ?", (word,))
        conn.execute("UPDATE devices SET label = ? WHERE id = 'dev:item1'", (word,))
    propose(conn, ("4", "identity", f"The {word} wrote."))
    pid = paragraph(conn, "4")
    with conn:  # a claim added by hand is called what its examiner typed
        conn.execute(
            "INSERT INTO claims (id, paragraph_id, text, claim_type, status)"
            " VALUES (?, ?, 'One.', 'event', 'accepted')",
            (word, pid),
        )
    first = conn.execute("SELECT text FROM govdoc_paragraphs WHERE id = ?", (pid,)).fetchone()[0]
    for path, form in (
        ("/stipulate", {"device": "dev:item1", "person": word}),
        ("/device/names", {"device": "dev:item1", "names": word}),
        ("/event/add", {"name": word, "first_day": "2026-03-14", "paragraph": pid,
                        "defined_as": " ".join(first.split()[:5])}),
        ("/claims/move", {"claim": word, "delta": "-1"}),
        ("/claim/edit", {"claim": word, "status": "removed"}),
        ("/case/backup", {"to": str(tmp_path / word)}),
        ("/case/backup", {"to": f"/dev/null/{word}"}),
        ("/claims/accept", {"paragraph": pid, "claims": word}),
    ):  # fmt: skip
        assert post(app, path, **form, next="/setup").status == 303
        for name in ("backup", *OPEN.values(), ""):
            step(app, name, claims="1" if name == "claims" else "")
    bad = tmp_path / f"{word}.pdf"
    bad.write_bytes(b"no")
    send_file(app, bad, "govdoc")
    step(app, "files")


def test_only_the_apps_own_page_can_accept_claims(app, conn):
    """Accepting is a decision: it needs the page's token, and a named examiner."""
    (one, *_), a, _b = _three(conn)
    form = {"paragraph": paragraph(conn, a), "claims": one}
    assert post(app, "/claims/accept", token="forged", **form).status == 403
    app.expert = None
    post(app, "/claims/accept", **form)
    app.expert = "Test Expert"
    assert statuses(conn)[one] == "proposed"
    assert app.handle(Request("GET", "/claims/accept", form, dict(HOST))).status == 404
    assert statuses(conn)[one] == "proposed"

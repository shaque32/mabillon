"""The phone-zone question on the app's screens (signed 2026-12-25, core/audit/zone_hold.py):
asked once per phone right after the import, kept on the Case page, and the signed waits line
beside the window on the claim page. Synthetic data only: the demo case and case01's reports."""

from __future__ import annotations

import html
import io
import json
import re
import shutil
from pathlib import Path

import pytest

from core import pipeline, zones
from core.audit import zone_hold
from core.casework import cases
from core.contracts import EvidenceStatus
from core.db import connect
from core.review import actions
from core.review.status import claim_states
from eval import demo, run_pipeline
from tests.test_read_more_setup import at_work
from ui import standing, zone_question
from ui.app import App, Request
from ui.pages import NO_ENTER

PORT = 8771
HOST = {"host": f"127.0.0.1:{PORT}"}


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    """The scripted demo with the phone-zone question left unanswered: the script answers it
    before its audit (eval/demo.build_scripted), and these tests are about the question."""
    root = tmp_path_factory.mktemp("demo-zone-question")
    home = demo.cases_dir(root)
    home.mkdir(parents=True)
    demo.build_scripted(home, zone_answer=None)
    return root


@pytest.fixture
def app(built, tmp_path) -> App:
    root = tmp_path / "demo"
    shutil.copytree(built, root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    a = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    a.open_case(case)
    a.expert = "Test Expert"
    return a


def _get(app: App, path: str, **query: str) -> str:
    r = app.handle(Request("GET", path, query, dict(HOST)))
    body = r.body.decode() if isinstance(r.body, bytes) else r.body
    return str(body)


def _post(app: App, path: str, **form: str):  # noqa: ANN202
    form.setdefault("token", app.token)
    return app.handle(Request("POST", path, {}, dict(HOST), form))


def _section(page: str) -> str:
    i = page.index("<section class='zone-question'")
    return page[i : page.index("</section>", i)]


def _phone(section: str, device: str) -> str:
    i = section.index(f"id='zone-{device}'")
    j = section.find("<div class='zone-phone'", i)
    return section[i : j if j != -1 else len(section)]


def _answers_logged(app: App) -> list[str]:
    conn = connect(app.case.db)
    try:
        return [
            p
            for (p,) in conn.execute(
                "SELECT payload_json FROM audit_log WHERE action = ? ORDER BY seq",
                (zone_hold.ANSWER_ACTION,),
            )
        ]
    finally:
        conn.close()


def test_the_case_page_asks_the_signed_question_once_per_phone_with_three_equal_choices(app):
    conn = connect(app.case.db)
    asked = zone_hold.asked(conn)
    conn.close()
    assert asked  # the demo's phones' files state their zone
    section = _section(_get(app, "/"))
    for did, _label, zone in asked:
        one = _phone(section, did)
        text = html.unescape(one)
        assert text.count(zone_hold.QUESTION.format(zone=zone)) == 1
        radios = re.findall(r"<label><input type='radio'[^>]*>", one)
        # three choices of one markup, only the value differs, in the signed order
        assert [re.search(r"value='(\w+)'", r).group(1) for r in radios] == [  # type: ignore[union-attr]
            k for k, _ in zone_hold.CHOICES
        ]
        assert len({re.sub(r"value='\w+'", "", r) for r in radios}) == 1
        assert "checked" not in one and "primary" not in one and "recommended" not in one
        words = re.findall(r"<label><input type='radio'[^>]*><span>([^<]*)</span>", one)
        assert [html.unescape(w) for w in words] == [t for _, t in zone_hold.CHOICES]
        # one real, enabled Save button stores whichever is chosen; Enter on a choice presses
        # the app's guard first (ui/pages.NO_ENTER), so it never answers by itself
        assert one.count("<button") == 2 and one.count("<button type='submit'>Save</button>") == 1
        assert one.index(NO_ENTER) < one.index("<button type='submit'>Save</button>")
        assert "disabled" not in one
        assert 'action="/device/zone-answer"' in one
    assert section.count("<form") == len(asked)


@pytest.mark.parametrize("answer", [k for k, _ in zone_hold.CHOICES])
def test_saving_each_answer_logs_it_and_shows_who_gave_it_and_when(app, answer):
    conn = connect(app.case.db)
    did, _label, _zone = zone_hold.asked(conn)[0]
    conn.close()
    r = _post(app, "/device/zone-answer", device=did, answer=answer, next="/")
    assert r.status == 303
    msg, err = app.flash
    assert not err
    words = dict(zone_hold.CHOICES)[answer]
    assert words in msg and "Run the audit again" in msg  # the demo has audited
    logged = _answers_logged(app)
    assert len(logged) == 1 and json.loads(logged[0])["answer"] == answer
    conn = connect(app.case.db)
    got = zone_hold.answers(conn)[did]
    conn.close()
    assert got.answer == answer and got.actor == "expert:Test Expert"
    one = _phone(_section(_get(app, "/")), did)
    text = html.unescape(re.sub(r"<[^>]+>", "", one))
    assert f"{words}, answered by Test Expert on " in text
    assert "UTC" in text  # when
    assert "A change applies when you run the audit again." in text
    other = "Mabillon cannot read another zone for this phone yet" in text
    unknown = "the report lists this phone in its Limitations" in text
    assert (other, unknown) == (answer == zone_hold.OTHER, answer == zone_hold.UNKNOWN)
    # the saved answer is written out, never picked in advance in the form
    assert "checked" not in one


def test_an_answer_can_be_changed_and_the_newest_is_shown(app):
    conn = connect(app.case.db)
    did = zone_hold.asked(conn)[0][0]
    conn.close()
    _post(app, "/device/zone-answer", device=did, answer=zone_hold.UNKNOWN)
    _post(app, "/device/zone-answer", device=did, answer=zone_hold.KEPT)
    assert len(_answers_logged(app)) == 2
    text = html.unescape(_phone(_section(_get(app, "/")), did))
    assert "Yes, it kept this zone</strong>, answered by" in text


def test_no_answer_chosen_is_refused_and_nothing_is_logged(app):
    conn = connect(app.case.db)
    did = zone_hold.asked(conn)[0][0]
    conn.close()
    _post(app, "/device/zone-answer", device=did)
    msg, err = app.flash
    assert err and "choose one of the three answers" in msg
    assert _answers_logged(app) == []


def _claims(app: App) -> tuple[list[str], list[str]]:
    """The demo's claims with a result that waits on a phone's zone, and those without."""
    conn = connect(app.case.db)
    try:
        states = claim_states(conn, run=pipeline.view_run(conn))
        held = [st.claim.id for st in states if zone_hold.held_results(st.checks)]
        clear = [st.claim.id for st in states if not zone_hold.held_results(st.checks)]
        return held, clear
    finally:
        conn.close()


def test_the_claim_page_shows_the_waits_line_only_when_a_result_waits(app):
    held, clear = _claims(app)
    assert held and clear
    conn = connect(app.case.db)
    st = next(s for s in claim_states(conn, run=pipeline.view_run(conn)) if s.claim.id == held[0])
    lines = zone_hold.waits_lines(conn, st.assumptions, st.checks)
    conn.close()
    page = _get(app, "/claim", id=held[0])
    text = html.unescape(page)
    for line in lines:
        assert text.count(line) == 1
    assert page.count("<p class='zone-waits'>") == len(lines)
    assert "href='/#zone-question'" in page  # the link to the question on the Case page
    # each line sits in the row of the window it is about ("What has to be true")
    assert re.search(r"<div class='ttl'>.*?</div><p class='zone-waits'>", page)
    for cid in clear:
        page = _get(app, "/claim", id=cid)
        assert "<p class='zone-waits'>" not in page
        assert "so it waits for your answer about the phone" not in html.unescape(page)


# -- at case setup, right after the import


HOST_UP = {"host": "127.0.0.1:8772"}


def _send(app: App, path: Path, kind: str) -> str:
    b = "zone-question-boundary"
    parts = [
        f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
        for k, v in {"token": app.token, "kind": kind}.items()
    ]
    parts.append(
        f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n".encode()
        + path.read_bytes()
        + b"\r\n"
    )
    parts.append(f"--{b}--\r\n".encode())
    body = b"".join(parts)
    req = Request(
        "POST",
        "/case/import",
        {},
        {**HOST_UP, "content-type": f"multipart/form-data; boundary={b}"},
    )
    r = app.handle_upload(req, io.BytesIO(body), len(body))
    return dict(r.headers).get("Location", "")


def _words(markup: str) -> str:
    """What a reader sees: tags out, one space between words."""
    markup = re.sub(r"<style>.*?</style>|<button type='submit' class='vh'.*?</button>", "", markup)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _shut(markup: str) -> str:
    """The page with everything a closed fold holds taken out."""
    return re.sub(r"<details(?![^>]*\bopen\b)[^>]*>(?:(?!<details).)*?</details>", "", markup)


def test_case_setup_asks_right_after_the_import_and_before_the_first_audit(tmp_path):
    meta = run_pipeline.ensure_reports("case01")
    report = next(
        run_pipeline.synthetic_dir("case01") / s["file"]
        for s in meta["sources"]
        if str(s["file"]).endswith(".xlsx")
    )
    a = App(home=tmp_path / "cases", port=8772, model_check=None)
    for path, form in (("/expert", {"name": "Test Expert"}), ("/case/new", {"name": "Zones"})):
        a.handle(Request("POST", path, {}, dict(HOST_UP), {"token": a.token, **form}))
    _send(a, run_pipeline.render_affidavit_pdf("case01", tmp_path / "affidavit.pdf"), "govdoc")
    landed = _send(a, report, "report")
    assert landed.startswith("/setup?open=files")  # where the import leads
    conn = connect(a.case.db)
    asked = zone_hold.asked(conn)
    conn.close()
    assert len(asked) == 1
    did, _label, zone = asked[0]
    question = zone_hold.QUESTION.format(zone=zone)

    def setup(**query: str) -> str:
        r = a.handle(Request("GET", "/setup", query, dict(HOST_UP)))
        page = str(r.body.decode() if isinstance(r.body, bytes) else r.body)
        return page.split("<main", 1)[1]

    # in view, over the files, whether the page is the one the import leads to or opened anew
    for page in (setup(open="files"), setup()):
        text = _words(_shut(page))
        assert "Step 1 of 5: answer the question about the phone's time zone" in text
        assert text.count(question) == 1 and text.index(question) < text.rindex(report.name)
        assert zone_question.WHY in text
        assert "class='primary'" not in page and "button primary" not in page
        assert "Go to step 2: where the AI runs" in text  # it holds nobody up
    # beside the other steps while it has no answer
    waits = "No answer yet about a phone's time zone"
    assert waits in _words(_shut(setup(open="model")))
    # once the next step is begun, that one opens
    post = Request(
        "POST", "/cloud/case", {}, dict(HOST_UP), {"token": a.token, "mode": "fast", "allowed": "1"}
    )
    a.handle(post)
    assert "Step 2 of 5: " in _words(setup())

    form = {"token": a.token, "device": did, "answer": zone_hold.UNKNOWN}
    back = {"next": "/setup?open=files"}
    r = a.handle(Request("POST", "/device/zone-answer", {}, dict(HOST_UP), {**form, **back}))
    assert r.status == 303 and dict(r.headers)["Location"].startswith("/setup?open=files")
    msg, err = a.flash
    assert not err and "I don't know" in msg and "It applies when you run the audit." in msg
    page = setup(open="files")
    text = _words(_shut(page))
    # answered: the files come first again, and the answer stands under them
    assert "Step 1 of 5: the document and 1 phone report are in" in text
    assert text.rindex(report.name) < text.index("I don't know , answered by Test Expert on ")
    assert "the report lists this phone in its Limitations" in text
    assert zone_question.WHY not in text and waits not in text + _words(_shut(setup(open="model")))
    assert "It applies when you run the audit." in _words(page)  # in the fold that changes it


# -- after an audit that left a result waiting: every page names the question as the next step


WAITS = "Results wait for your answers about 2 phones' time zones"
NEXT = {
    "/": "Next: step 5 of 9 Answer about 2 phones' time zones Answer below, and make any other "
    "change you need. Then run the audit again, once: an answer counts only in an audit.",
    "/setup": f"This case is audited. {WAITS} Go to the questions",
    "/cases": f"{WAITS}. Next: answer on Case overview.",
    "/help": f"{WAITS} Go to the questions",
    "/report": "Not finished: results wait for your answers about 2 phones' time zones",
    "/run": f"The audit is finished. {WAITS}. Go to the questions",
}


def _page(app: App, path: str) -> str:
    return _get(app, path).split("<main", 1)[1]


@pytest.mark.parametrize("path", NEXT)
def test_every_page_that_says_what_is_next_names_the_question(app, path):
    page = _page(app, path)
    assert NEXT[path] in _words(page)
    leads = re.findall(r"<a class='button primary' href='([^']+)'>([^<]+)</a>", page)
    if path != "/cases":  # there the button opens the case
        there = "#zone-question" if path == "/" else "/#zone-question"
        assert leads == [(there, "Go to the questions")]


def _late(app: App) -> None:
    """One phone report came in after the audit."""
    conn = connect(app.case.db)
    conn.execute("UPDATE sources SET imported_at_utc = '2099-01-01T00:00:00Z' WHERE id = 'item2'")
    conn.commit()
    conn.close()


def _decide(app: App) -> None:
    """The examiner decides on a record after the audit."""
    conn = connect(app.case.db)
    item = next(x for st in claim_states(conn) for x in standing.open_items(st))
    actions.decide_evidence(conn, item.id, EvidenceStatus.ACCEPTED, "expert:Test Expert", "Read.")
    conn.close()


def _audit_step(app: App) -> str:
    """What Set up says of the audit: its own row."""
    return _words(_page(app, "/setup").split("<li id='run'>", 1)[1].split("</li>", 1)[0])


def _after_a_decision(app: App) -> str:
    """What Set up offers after a decision on a record, as HTML."""
    row = _page(app, "/setup").split("<b>A decision on a record", 1)[1]
    return row.split("<div class='r'>", 1)[1].split("</div>", 1)[0]


def _audited(app: App) -> str:
    """What Case overview says of the audit: its own step."""
    return _words(_page(app, "/").split("claims audited", 1)[1].split("</li>", 1)[0])


CHANGED = "Something was added or changed after it"


def test_a_waiting_result_puts_no_verdict_out_of_date(app):
    """Nothing came in or changed after the audit, so only what waits is named."""
    but = "up to date, except for the results that wait for your answers."
    assert but in _audit_step(app) and "out of date" not in _audit_step(app)
    assert _after_a_decision(app) == "Up to date now"
    assert WAITS in _audited(app) and CHANGED not in _audited(app)
    card = _words(_page(app, "/report").split("id='save'", 1)[1])
    assert "A copy saved now lists what is not answered in its Limitations." in card


def test_a_phone_report_that_came_in_while_a_result_waits_is_named_and_the_question_is_first(app):
    _late(app)
    page = _page(app, "/setup")
    said = f"This case is audited. A phone report was added since. {WAITS} Go to the questions"
    assert said in _words(page)
    assert "<a class='button primary' href='/#zone-question'>Go to the questions</a>" in page
    assert page.count("primary") == 1  # not the audit, which would hold the same results again
    assert "now out of date." in _audit_step(app)
    assert _after_a_decision(app) == "Only a full audit brings them up to date"
    assert WAITS in _audited(app) and CHANGED in _audited(app)


def test_a_decision_made_while_a_result_waits_is_not_said_to_be_in_the_verdicts(app):
    _decide(app)
    assert "now out of date." in _audit_step(app)
    assert "Re-run verdicts</button>" in _after_a_decision(app)
    card = _words(_page(app, "/report").split("id='save'", 1)[1])
    assert "Answer and run the audit again first." in card
    assert "A copy saved now prints verdicts that are out of date, and says so." in card


def test_the_step_that_starts_an_audit_says_to_answer_first(app):
    _post(app, "/cloud/case", mode="local")
    waits = "No answer yet about 2 phones' time zones. Answer in step 1 first"
    assert waits in _words(_shut(_get(app, "/setup", open="run")))
    conn = connect(app.case.db)
    asked = [did for did, _label, _zone in zone_hold.asked(conn)]
    conn.close()
    for did in asked:
        _post(app, "/device/zone-answer", device=did, answer=zone_hold.UNKNOWN)
    assert "No answer yet about" not in _words(_get(app, "/setup", open="run"))


def test_answers_lead_on_to_one_more_audit_and_the_page_opens_at_its_top_after_the_last(app):
    conn = connect(app.case.db)
    asked = [did for did, _label, _zone in zone_hold.asked(conn)]
    conn.close()
    assert len(asked) == 2
    for n, did in enumerate(asked, 1):
        one = _phone(_section(_page(app, "/")), did)
        back = "/" if n == len(asked) else f"/#zone-{did.replace(':', '%3A')}"
        assert f'name="next" value="{back}"' in one
        _post(app, "/device/zone-answer", device=did, answer=zone_hold.KEPT, next="/")
        page = _page(app, "/")
        if n < len(asked):
            assert "Answer about a phone's time zone" in _words(page)
            assert "href='#zone-question'>Go to the question</a>" in page
    text = _words(page)
    assert "what you said about a phone changed after the last audit" in text
    assert "href='/setup?open=run#run'>Go to Run the audit</a>" in page
    # nothing waits for an answer, so the answers stand after the case's own state
    assert text.index("Beyond the claims") < text.index("Each phone's time zone")


def test_while_an_audit_runs_the_question_is_shown_and_not_asked(app):
    app.jobs.current = at_work("audit")
    app.jobs.current.db = app.case.db
    try:
        for page in (_page(app, "/"), _get(app, "/setup", open="files").split("<main", 1)[1]):
            section = _section(page)
            assert "<form" not in section
            assert _words(section).count("You can answer when the audit is done.") == 2
    finally:
        app.jobs.current = None


def test_two_answers_to_change_are_told_apart_by_a_screen_reader(app):
    conn = connect(app.case.db)
    asked = [(did, label) for did, label, _zone in zone_hold.asked(conn)]
    conn.close()
    for did, _label in asked:
        _post(app, "/device/zone-answer", device=did, answer=zone_hold.OTHER)
    folds = [_words(x) for x in re.findall(r"<summary>(.*?)</summary>", _section(_get(app, "/")))]
    assert folds == [f"Change the answer for {label}" for _did, label in asked]


def test_an_answer_sent_from_a_page_shown_before_its_phone_s_file_was_replaced_is_refused(app):
    """Grok on #405: the answer form sends the file it showed; an answer saved once another file
    holds the phone's id (one removed and another added under its name meanwhile) is refused, and
    nothing is logged."""
    section = _section(_get(app, "/"))
    conn = connect(app.case.db)
    did = zone_hold.asked(conn)[0][0]
    conn.close()
    shown = re.search(r"name='file' value='([0-9a-f]{64})'", _phone(section, did))
    assert shown is not None
    conn = connect(app.case.db)
    try:
        assert shown.group(1) == zones.device_files(conn)[did]
        with conn:  # stands in for the file removed and another added under its name
            conn.execute(
                "UPDATE sources SET sha256 = ? WHERE id = (SELECT source_id FROM devices"
                " WHERE id = ?)",
                ("1" * 64, did),
            )
    finally:
        conn.close()
    before = len(_answers_logged(app))
    _post(app, "/device/zone-answer", device=did, answer=zone_hold.KEPT, file=shown.group(1))
    msg, err = app.flash
    assert err and "was replaced since the page was shown" in msg
    assert len(_answers_logged(app)) == before

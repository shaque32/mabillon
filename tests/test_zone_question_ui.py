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

from core import pipeline
from core.audit import zone_hold
from core.casework import cases
from core.db import connect
from core.review.status import claim_states
from eval import demo, run_pipeline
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
    app.handle_upload(req, io.BytesIO(body), len(body))
    return app.flash[0] if app.flash else ""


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
    _send(a, report, "report")
    _send(a, run_pipeline.render_affidavit_pdf("case01", tmp_path / "affidavit.pdf"), "govdoc")
    conn = connect(a.case.db)
    asked = zone_hold.asked(conn)
    conn.close()
    assert len(asked) == 1
    did, _label, zone = asked[0]

    def setup() -> str:
        r = a.handle(Request("GET", "/setup", {}, dict(HOST_UP)))
        return str(r.body.decode() if isinstance(r.body, bytes) else r.body)

    page = setup()
    files = page[page.index("<h2 id='files'>") - 400 : page.index("<h2 id='claims'>")]
    assert zone_hold.QUESTION.format(zone=zone) in html.unescape(files)
    # the files step is done, and its row is drawn open while the question waits, with a chip
    assert "step row done" in files and "<details class='panel srow' open>" in files
    assert "Time zone question" in files
    r = a.handle(
        Request(
            "POST",
            "/device/zone-answer",
            {},
            dict(HOST_UP),
            {"token": a.token, "device": did, "answer": zone_hold.UNKNOWN, "next": "/setup"},
        )
    )
    assert r.status == 303
    msg, err = a.flash
    assert not err and "I don't know" in msg and "It applies when you run the audit." in msg
    page = setup()
    files = page[page.index("<h2 id='files'>") - 400 : page.index("<h2 id='claims'>")]
    # answered: the row folds again like any done step, the answer kept inside it
    assert "<details class='panel srow'>" in files and "Time zone question" not in files
    text = html.unescape(re.sub(r"<[^>]+>", "", page))
    assert "I don't know, answered by Test Expert on " in text
    assert "It applies when you run the audit." in text
    assert "the report lists this phone in its Limitations" in text

"""The Cases page (ui/cases_page.py): what each case in the list needs first, the form that makes a
case, and the first page after installing.

A refused form comes back to this page whatever case is open, says what is wrong at its field, and
keeps the names typed but never a passphrase. A case that cannot be opened says why and what to do,
and has no button. The demo case (eval/demo.py) stands for an audited one: synthetic data, and no
model runs.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import encryption, pipeline
from core.casework import cases, jobs, protect
from core.db import connect
from core.encryption import EncryptionError
from core.ingest import tested
from core.report.html import stand_in_banner
from core.support import errors as support_errors
from eval import demo
from tests.test_chain_on_open import EXPERT, PASS, PORT, get, post, tamper
from ui import cases_page
from ui import standing as S
from ui.app import App

DEMO = "Demo: Petrov and Reyes phones (synthetic case01)"
OKAFOR = "State v. Okafor (synthetic)"
FAST_KDF = encryption.Kdf(n=2**4)  # these tests are not about the strength of the key
FORM = {
    "expert": "Test Expert",
    "name": OKAFOR,
    "encrypt": "1",
    "passphrase": PASS,
    "passphrase2": PASS,
}


def _app(home: Path, expert: str | None = "Test Expert", **more: object) -> App:
    return App(
        home=home,
        port=PORT,
        expert=expert,
        model_check=None,
        cloud_config=home.parent / "cloud.json",
        **more,  # type: ignore[arg-type]
    )


def _made(home: Path, name: str = OKAFOR, passphrase: str | None = None) -> cases.Case:
    """A new case, its recovery key written down."""
    case = cases.create_case(home, name, EXPERT, passphrase=passphrase, kdf=FAST_KDF)
    if passphrase is not None:
        case.save_settings(**{cases.RECOVERY_UNCONFIRMED: False})
    return case


def _page(app: App, **query: str) -> str:
    """The page as it is drawn now, without its style sheet."""
    r = get(app, "/cases", **query)
    assert r.status == 200
    return re.sub(r"<style>.*?</style>", "", r.text, flags=re.S)


def _words(part: str) -> str:
    """What a reader sees: no tags, one space between words."""
    part = re.sub(r"<svg\b.*?</svg>", "", part, flags=re.S)
    part = re.sub(r"</?(?!b\b|a\b|span\b)\w+\b[^>]*>", " ", part)  # these stand inside a sentence
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", part)).split())


def _main(page: str) -> str:
    return page[page.index("<main") : page.index("</main>")]


def _rows(app: App) -> dict[str, str]:
    """The list as it is drawn now: each case's name and its row."""
    rows = re.findall(r"<li class='cs-row'.*?</li>", _page(app), re.S)
    return {_words(re.search(r"<h2.*?</h2>", row, re.S)[0]): row for row in rows}  # type: ignore[index]


def _forms(part: str) -> list[str]:
    return re.findall(r"<form method=\"post\" action=\"([^\"]+)\"", part)


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    return demo.cases_dir(root)


@pytest.fixture
def home(built: Path, tmp_path: Path) -> Path:
    """A cases folder with the demo case in it."""
    return Path(shutil.copytree(built, tmp_path / "cases"))


@pytest.fixture(autouse=True)
def _no_key_left() -> Iterator[None]:
    yield
    encryption.forget_all()


# ---------------------------------------------------------------- making a case


def test_one_form_saves_the_name_and_makes_the_first_case(tmp_path):
    names = tmp_path / "examiner.json"
    app = _app(tmp_path / "cases", expert=None, name_file=names)
    first = _main(_page(app))
    assert "Start your first case" in _words(first) and _forms(first) == ["/case/new"]
    assert _main(_page(app, new="1")) == first

    r = post(app, "/case/new", **FORM)
    assert r.status == 303 and str(r.header("Location")).startswith("/setup")
    assert app.expert == "Test Expert" and json.loads(names.read_text()) == {"name": "Test Expert"}
    (case,) = cases.list_cases(app.home)  # type: ignore[arg-type]
    assert case.name == OKAFOR and app.case == case and protect.state(case) == "encrypted"
    conn = connect(case.db)
    log = conn.execute("SELECT actor, action FROM audit_log ORDER BY seq").fetchall()
    conn.close()
    assert log == [("expert:Test Expert", "case.create")]

    later = _main(_page(app, new="1"))  # another case, by the same examiner
    assert "Start your first case" not in later and "name='expert'" not in later


@pytest.mark.parametrize(
    ("typed", "field", "said"),
    [
        ({"expert": " "}, "expert", "Enter your name, in up to 60 characters."),
        ({"expert": "x" * 61}, "expert", "Enter your name, in up to 60 characters."),
        ({"name": ""}, "name", "Name the case, in up to 80 characters."),
        (
            {"passphrase2": PASS + " twice"},
            "passphrase",
            "The two passphrases are different. Type both again.",
        ),
        (
            {"passphrase": "hunter2", "passphrase2": "hunter2"},
            "passphrase",
            "Use at least 12 characters. A few words in a row is easiest.",
        ),
        (
            {"passphrase": "horse\tbattery staple", "passphrase2": "horse\tbattery staple"},
            "passphrase",
            "It has characters that cannot be typed back reliably. Use letters, digits and spaces.",
        ),
    ],
)
def test_a_refused_case_is_said_at_its_field_and_keeps_only_the_names(tmp_path, typed, field, said):
    app = _app(tmp_path / "cases", expert=None)
    form = {**FORM, **typed}
    r = post(app, "/case/new", **form)
    assert (r.status, r.header("Location")) == (303, "/cases?new=1")
    assert app.case is None and app.expert is None and not (tmp_path / "cases").exists()

    page = _page(app, new="1")
    assert "Not made yet: " in page
    fields = {name: x for x, name in re.findall(r"(<input\b[^>]* name='(\w+)'[^>]*>)", page)}
    wrong = {name for name, x in fields.items() if "aria-invalid='true'" in x}
    assert wrong == ({"passphrase", "passphrase2"} if field == "passphrase" else {field})
    assert all("-help wrong'" in fields[name] for name in wrong)  # what is wrong is read with it
    assert said in _words(page.split("<div id='wrong'", 1)[1].split("</div>", 1)[0])
    assert [name for name, x in fields.items() if " autofocus" in x] == [field]
    for name in ("expert", "name"):
        assert (f"value='{form[name]}'" in fields[name]) == bool(form[name])
    for secret in (form["passphrase"], form["passphrase2"]):
        assert secret not in page and secret not in repr(vars(app))

    again = _page(app, new="1")  # said once, and nothing typed stays behind
    assert "aria-invalid" not in again and "Not made yet" not in again and OKAFOR not in again


def test_the_passphrase_counts_only_with_the_tick(tmp_path):
    """CSS hides the passphrase fields when the tick is taken out, and a browser without `:has`
    shows both parts. So the server goes by the tick alone, and both parts are true as they read."""
    app = _app(tmp_path / "cases")
    page = _main(_page(app))
    assert "name='encrypt' value='1' checked" in page
    assert "Mabillon cannot recover a lost passphrase." in page
    assert "Without the tick: Not encrypted. Anyone using your login" in _words(page)

    post(app, "/case/new", name=" ", passphrase="typed before the tick came out")
    assert "value='1' checked" not in _page(app, new="1")  # it comes back without it
    post(app, "/case/new", name=OKAFOR, passphrase="typed before the tick came out")
    assert app.case is not None and protect.state(app.case) == "plain" and app.recovery is None


def test_a_cases_folder_that_cannot_be_used_is_said_and_nothing_is_kept(tmp_path):
    (tmp_path / "taken").write_text("a file, not a folder")
    app = _app(tmp_path / "taken" / "cases", expert=None)
    assert post(app, "/case/new", **FORM).header("Location") == "/cases?new=1"
    page = _page(app, new="1")
    assert f"value='{OKAFOR}'" in page
    assert f"Not made yet: Mabillon cannot make a case in {app.home} (" in _words(page)
    assert app.expert is None and app.case is None


def test_what_was_typed_comes_back_as_text(tmp_path):
    """Quotes, markup and a word Mabillon never says, in both names and in the cases folder."""
    (tmp_path / "leader").write_text("a file, not a folder")
    app = _app(tmp_path / "leader" / "cases", expert=None)
    name = 'O\'Brien "x" <b>v.</b> Leader'
    post(app, "/case/new", **{**FORM, "expert": name, "name": name})
    page = _page(app, new="1")
    assert "Not made yet: Mabillon cannot make a case in " in _words(page)
    assert page.count(f"value='{html.escape(name)}'") == 2 and "<b>v.</b>" not in page


def test_a_refused_form_comes_back_here_and_leaves_the_open_case_alone(tmp_path):
    app = _app(tmp_path / "cases")
    other = _made(app.home, OKAFOR, PASS)  # type: ignore[arg-type]
    protect.lock(other)
    mine = _made(app.home, "United States v. Petrov (synthetic)")  # type: ignore[arg-type]
    app.open_case(mine)
    before = mine.db.read_bytes()

    for typed, said in (
        ("not the passphrase", "That does not open this case. In a passphrase, capital letters"),
        (" ", "Type this case's passphrase or its recovery key."),
    ):
        r = post(app, "/case/open", case=other.folder.name, passphrase=typed, next="/claims")
        assert (r.status, r.header("Location")) == (303, "/cases") and app.case == mine
        rows = _rows(app)
        assert said in _words(rows[OKAFOR]) and " autofocus>" in rows[OKAFOR]
        assert "Mabillon cannot recover a lost passphrase." in rows[OKAFOR]
        assert "not the passphrase" not in "".join(rows.values())
        assert "Go to this case" in rows[mine.name] and "aria-invalid" not in rows[mine.name]
        assert "aria-invalid" not in "".join(_rows(app).values())  # said once

    r = post(app, "/case/new", **{**FORM, "name": ""}, next="/claims")
    assert r.header("Location") == "/cases?new=1" and app.case == mine
    assert "Name the case, in up to 80 characters." in _page(app, new="1")
    assert mine.db.read_bytes() == before  # neither the forms nor this page wrote to it


def test_a_case_name_with_a_word_mabillon_never_says_can_still_be_refused(tmp_path):
    app = _app(tmp_path / "cases")
    case = _made(app.home, "United States v. Leader (synthetic)", PASS)  # type: ignore[arg-type]
    protect.lock(case)
    post(app, "/case/open", case=case.folder.name, passphrase="not the passphrase")
    assert "that passphrase or recovery key does not open this case." in _words(_page(app))


# ---------------------------------------------------------------- what a case needs first


def _standing(
    step: int,
    *,
    run: bool = True,
    waiting: int = 0,
    claims: int = 3,
    judged: int = 3,
    to_confirm: int = 0,
    partial: bool = False,
    proposed: int = 0,
    document: bool = False,
    zones: frozenset[str] = frozenset(),
) -> S.Standing:
    def claim(status: str) -> SimpleNamespace:
        return SimpleNamespace(claim=SimpleNamespace(status=SimpleNamespace(value=status)))

    states = [claim("proposed")] * proposed + [claim("accepted")] * (claims - proposed)
    return SimpleNamespace(  # type: ignore[return-value]
        run={} if run else None,
        next_step=step,
        waiting=states[:waiting],
        states=states,
        judged=states[:judged],
        to_confirm=states[:to_confirm],
        partial=partial,
        ready=(SimpleNamespace(step="files", ok=document),),
        zones=zones,
        zones_wait=S.Standing.zones_wait.fget(SimpleNamespace(zones=zones)),  # type: ignore[attr-defined]
        undecided=proposed,
        undecided_wait=S.Standing.undecided_wait.fget(SimpleNamespace(undecided=proposed)),  # type: ignore[attr-defined]
    )


@pytest.mark.parametrize(
    ("st", "said"),
    [
        (
            _standing(S.FILES, run=False),
            "Set-up not finished. Next: import the government's document.",
        ),
        (
            _standing(S.FILES, run=False, document=True),
            "Set-up not finished. Next: import at least one phone report.",
        ),
        (_standing(S.AI, run=False), "Set-up not finished. Next: choose where the AI runs."),
        (_standing(S.CLAIMS, run=False), "Set-up not finished. Next: add the claims to check."),
        (
            _standing(S.CLAIMS, run=False, proposed=1),
            "Set-up not finished. Next: check 1 proposed claim.",
        ),
        (
            _standing(S.CLAIMS, run=False, proposed=2),
            "Set-up not finished. Next: check 2 proposed claims.",
        ),
        (_standing(S.PHONES, run=False), "Set-up not finished. Next: say who used each phone."),
        (_standing(S.AUDIT, run=False), "Ready for the audit. Next: start it on Set up and run."),
        (
            _standing(S.AUDIT, claims=23, judged=5, partial=True, waiting=1),
            "The audit stopped after 5 of 23 claims. Next: resume it on Set up and run. "
            "1 claim needs you.",
        ),
        (
            _standing(S.CLAIMS, claims=23, judged=5, partial=True, proposed=2),
            "The audit stopped after 5 of 23 claims. Next: check 2 proposed claims, then resume it "
            "on Set up and run.",
        ),
        (
            _standing(S.AUDIT, judged=2),
            "1 claim has no verdict yet. Next: run the audit again on Set up and run.",
        ),
        (
            _standing(S.CLAIMS, judged=2, proposed=1, waiting=2),
            "1 proposed claim waits for you to check. Next: check it on Set up and run. "
            "2 claims need you.",
        ),
        (
            _standing(S.CLAIMS, judged=1, proposed=2),
            "2 proposed claims wait for you to check. Next: check them on Set up and run.",
        ),
        (
            _standing(S.AUDIT, waiting=2),
            "The verdicts need a new audit. Next: run the audit again on Set up and run. "
            "2 claims need you.",
        ),
        (
            _standing(S.AUDIT, zones=frozenset({"dev:a"})),
            "Results wait for your answer about a phone's time zone. Next: answer on Case "
            "overview.",
        ),
        (
            _standing(S.AUDIT, zones=frozenset({"dev:a", "dev:b"}), waiting=2),
            "Results wait for your answers about 2 phones' time zones. Next: answer on Case "
            "overview. 2 claims need you.",
        ),
        (_standing(S.RERUN), "The verdicts are out of date. Next: re-run them."),
        (_standing(S.REVIEW, waiting=1), "1 claim needs you"),
        (_standing(S.REVIEW, waiting=3), "3 claims need you"),
        (_standing(S.CONFIRM, to_confirm=1), "1 verdict waits for you to confirm it"),
        (_standing(S.CONFIRM, to_confirm=2), "2 verdicts wait for you to confirm them"),
        (_standing(S.SAVE), "Every verdict is confirmed. Next: save the report."),
        (
            _standing(S.AUDIT, claims=0, judged=0),
            "No claims are left in this case. Next: add the claims to check.",
        ),
    ],
)
def test_a_row_names_the_one_next_step(st, said):
    assert _words(cases_page.needs(st)) == said


def test_an_audited_case_counts_the_claims_that_claims_lists_and_says_it_is_scripted(home):
    app = _app(home)
    row = _rows(app)[DEMO]
    assert "3 claims need you" in _words(row) and "Not encrypted" in row
    (case,) = cases.list_cases(home)
    app.open_case(case)
    assert "<h1>3 claims need you</h1>" in get(app, "/claims").text

    conn = connect(case.db)
    banner = _words(stand_in_banner(pipeline.view_run(conn)))  # type: ignore[arg-type]
    conn.close()
    first, rest = banner.split("not made by a person.", 1)
    assert f"{first}not made by a person" in _words(row) and rest.strip() in _words(row)
    # the row says it, so the band that heads the case's other pages does not say it twice
    assert _page(app).count("Demo case: synthetic data.") == 1


def test_a_running_audit_is_not_listed_as_stopped_and_no_other_case_opens(home):
    app = _app(home)
    other = _made(home)
    case = next(c for c in cases.list_cases(home) if c.name == DEMO)
    app.open_case(case)
    conn = connect(case.db)  # as an audit under way leaves it: some claims done, none completed
    conn.execute("UPDATE pipeline_runs SET status = 'running'")
    conn.commit()
    conn.close()
    assert "The audit stopped after 23 of 23 claims." in _words(_rows(app)[DEMO])

    job = app.jobs.current = jobs.Job("audit", case.db, done=5, total=23)
    page = _main(_page(app))
    row = _rows(app)[DEMO]
    assert "The audit is running: 5 of 23 claims finished." in _words(row)
    assert "stopped" not in row and "<a href='/run'>See the progress</a>" in row
    assert _forms(page) == [] and OKAFOR in page  # listed, and why it has no button:
    assert (
        f"An audit is running for {DEMO}. You can open another case, or make a new one, when it "
        "finishes, or after you stop it."
    ) in _words(page)
    r = post(app, "/case/open", case=other.folder.name)  # a page drawn before the audit began
    assert r.header("Location") == "/cases" and app.case == case
    assert "Not opened: " in _page(app)

    job.stop.set()
    assert "The audit is stopping: 5 of 23 claims finished." in _words(_rows(app)[DEMO])
    job.end("stopped", "Stopped.")
    page = _main(_page(app))
    assert _forms(page) == ["/case/open"] and "An audit is running" not in page


@pytest.mark.parametrize(
    ("job", "row", "note"),
    [
        (
            {"kind": "propose", "done": 3, "total": 17},
            "The AI is proposing claims: 3 of 17 paragraphs. See the claims",
            f"The AI is proposing claims for {OKAFOR}. You can open another case, or make a new "
            "one, when it finishes.",
        ),
        (
            {"kind": "model_check"},
            "The AI model is being checked. See the result",
            f"The AI model is being checked for {OKAFOR}. You can open another case, or make a "
            "new one, when that is done.",
        ),
    ],
)
def test_other_work_on_a_case_is_named_too(tmp_path, job, row, note):
    app = _app(tmp_path / "cases")
    app.open_case(_made(app.home))  # type: ignore[arg-type]
    app.jobs.current = jobs.Job(db=app.case.db, **job)  # type: ignore[union-attr]
    assert row in _words(_rows(app)[OKAFOR])
    assert note in _words(_page(app)) and note in _words(_page(app, new="1"))


# ---------------------------------------------------------------- how a case is kept


def test_a_new_cases_recovery_key_is_waited_for_and_never_shown_here(tmp_path):
    app = _app(tmp_path / "cases")
    post(app, "/case/new", **FORM)
    assert app.recovery is not None
    key = app.recovery[1]
    row = _rows(app)[OKAFOR]
    assert (
        "Its recovery key is not written down yet. Write it down now, on Set up and run. It is "
        "shown only once."
    ) in _words(row)
    assert "href='/setup#recovery'" in row and key not in _page(app)

    encryption.forget_all()  # Mabillon was closed before it was written down: that key is gone
    app = _app(tmp_path / "cases")
    no_key = "This case may have no usable recovery key."
    row = _words(_rows(app)[OKAFOR])
    assert f"{no_key} Unlock it, then make a new one on Set up and run." in row
    post(app, "/case/open", case=cases.list_cases(app.home)[0].folder.name, passphrase=PASS)  # type: ignore[arg-type]
    assert f"{no_key} Make a new one on Set up and run." in _words(_rows(app)[OKAFOR])


def test_an_encryption_that_did_not_finish_says_what_is_readable(tmp_path, monkeypatch):
    app = _app(tmp_path / "cases")
    case = _made(app.home)  # type: ignore[arg-type]
    real = protect._replace

    def fail_on_database(src: Path, dst: Path) -> None:
        if dst == case.db:
            raise OSError("synthetic crash before the database is swapped")
        real(src, dst)

    monkeypatch.setattr(protect, "_replace", fail_on_database)
    with pytest.raises(OSError, match="synthetic crash"):
        protect.encrypt_case(case, PASS, EXPERT, again=PASS)
    said = "Encryption not finished: part of this case is still readable on disk."
    row = _words(_rows(app)[OKAFOR])
    assert f"{said} Finish it on Set up and run." in row and "Partly encrypted" in row
    encryption.forget_all()
    locked = _rows(app)[OKAFOR]
    assert f"{said} Unlock it, then finish on Set up and run." in _words(locked)
    assert "Partly encrypted, locked" in locked and "type='password'" in locked


def test_an_encrypted_case_that_cannot_be_read_is_never_called_not_encrypted(tmp_path):
    app = _app(tmp_path / "cases")
    case = _made(app.home, OKAFOR, PASS)  # type: ignore[arg-type]
    protect.lock(case)
    key = encryption.key_path(case.db)
    whole = key.read_bytes()

    def row() -> str:
        drawn = _rows(app)[OKAFOR]
        assert "Not encrypted" not in drawn and _forms(drawn) == []  # it could only refuse
        return _words(drawn)

    key.write_text("damaged")
    assert (
        "Its key file is damaged, so neither the passphrase nor the recovery key opens this case. "
        "Put back case.key from a backup of the case."
    ) in row()
    key.unlink()
    assert (
        "Its key file is missing, so nothing opens this case. Put case.key back in the case's "
        "folder, or restore the case from a backup."
    ) in row()
    settings = json.loads(case.settings_path.read_text())
    del settings[cases.RECOVERY_UNCONFIRMED]  # now nothing tells it from a damaged file
    case.settings_path.write_text(json.dumps(settings))
    assert "it is damaged, or its key file is missing" in row() and "Encrypted or damaged" in row()

    key.write_bytes(whole)  # put back, as the row says
    assert "Locked. Unlock it to see what needs you." in _words(_rows(app)[OKAFOR])


def test_without_the_encryption_library_an_encrypted_case_says_what_to_do(tmp_path, monkeypatch):
    app = _app(tmp_path / "cases")
    protect.lock(_made(app.home, OKAFOR, PASS))  # type: ignore[arg-type]

    def missing() -> None:
        raise EncryptionError("the sqlcipher3 package is missing")

    monkeypatch.setattr(encryption, "require", missing)
    row = _rows(app)[OKAFOR]
    assert _forms(row) == []
    assert (
        "This copy of Mabillon cannot open encrypted cases. Run Mabillon's installer again."
    ) in _words(row)
    post(app, "/case/new", **{**FORM, "name": "Another (synthetic)"})  # and none can be made
    page = _words(_page(app, new="1"))
    assert "Not made yet: the sqlcipher3 package is missing." in page and app.case is None


# ---------------------------------------------------------------- a case that cannot be read


@pytest.mark.parametrize(
    ("err", "said", "opens"),
    [
        (
            sqlite3.OperationalError("database is locked"),
            "This case is busy: something is writing to it. Wait a moment, then open this page "
            "again.",
            False,
        ),
        (
            sqlite3.DatabaseError("database disk image is malformed"),
            "This case cannot be read. Database disk image is malformed. Restore it from a "
            "backup, or make a new case from the original files.",
            False,
        ),
        (
            PermissionError(13, "Permission denied"),
            "This case cannot be read. Permission denied. Check that its folder is still there, "
            "and that your account on this computer may open it.",
            False,
        ),
        (
            pipeline.StoredVerdictInvalid("a stored verdict breaks a rule"),
            "A stored verdict cannot be shown. Next: open the case and re-run the verdicts. No AI "
            "runs.",
            True,
        ),
        (
            RuntimeError("synthetic fault in one case"),
            "Where this case stands cannot be read. Open it to go on. Save a bug report",
            True,
        ),
    ],
)
def test_one_case_that_cannot_be_read_says_why_and_keeps_the_others(
    home, monkeypatch, err, said, opens
):
    support_errors.clear()
    app = _app(home)
    case = _made(home)
    real = cases_page._read_open

    def read(of: cases.Case, *rest: object) -> cases_page.Row:
        if of.db == case.db:
            raise err
        return real(of, *rest)  # type: ignore[arg-type]

    monkeypatch.setattr(cases_page, "_read_open", read)
    rows = _rows(app)
    assert said in _words(rows[OKAFOR]) and bool(_forms(rows[OKAFOR])) == opens
    assert "3 claims need you" in rows[DEMO] and _forms(rows[DEMO]) == ["/case/open"]
    # an unexpected one is noted for the bug report, once however often the list is opened
    _rows(app)
    noted = [n.types for n in support_errors.recent()]
    assert noted == ([("RuntimeError",)] if isinstance(err, RuntimeError) else [])
    support_errors.clear()

    monkeypatch.setattr(cases_page, "_read_open", real)
    if not opens:  # it can end with no file changed, so it is not remembered
        assert "Set-up not finished." in _rows(app)[OKAFOR]


def test_a_broken_log_found_on_unlocking_stays_on_the_row_until_a_file_changes(tmp_path):
    app = _app(tmp_path / "cases")
    case = _made(app.home, OKAFOR, PASS)  # type: ignore[arg-type]
    whole = case.db.read_bytes()
    conn = connect(case.db)
    tamper(conn, 1)
    conn.close()
    protect.lock(case)
    assert "Locked. Unlock it to see what needs you." in _words(_rows(app)[OKAFOR])

    post(app, "/case/open", case=case.folder.name, passphrase=PASS)
    assert app.case is None and protect.is_locked(case)  # shut again, its key out of memory
    assert "Not opened: " in _page(app)
    for _ in range(2):
        row = _rows(app)[OKAFOR]
        assert _forms(row) == []
        assert (
            "Review blocked: this case was changed outside Mabillon. Its audit log breaks at "
            "entry 1, so it cannot be opened for review or reported. Restore it from a backup, or "
            "make a new case from the original files."
        ) in _words(row)

    case.db.write_bytes(whole)  # restored
    assert _forms(_rows(app)[OKAFOR]) == ["/case/open"]
    post(app, "/case/open", case=case.folder.name, passphrase=PASS)
    assert app.case == case


# ---------------------------------------------------------------- the list itself


def test_the_open_case_stands_first_then_the_one_used_last(tmp_path):
    app = _app(tmp_path / "cases")
    names = ["A (synthetic)", "B (synthetic)", "C (synthetic)"]
    made = [_made(app.home, name) for name in names]  # type: ignore[arg-type]
    for n, case in enumerate(made):
        os.utime(case.db, (1_790_000_000 + 60 * n,) * 2)
    assert list(_rows(app)) == names[::-1]
    app.open_case(made[0])
    assert list(_rows(app)) == [names[0], names[2], names[1]]
    assert "Open now" in _rows(app)[names[0]] and "Open now" not in _rows(app)[names[2]]


def test_a_name_is_text_and_two_of_the_same_name_show_their_folders(tmp_path):
    app = _app(tmp_path / "cases")
    name = "<b>Okafor</b> & Sons (synthetic)"
    for of in (name, name, "State v. Reyes (synthetic)"):
        _made(app.home, of)  # type: ignore[arg-type]
    page = _page(app)
    assert "<b>Okafor</b>" not in page
    rows = re.findall(r"<li class='cs-row'.*?</li>", page, re.S)
    named = [_words(row) for row in rows if name in _words(row)]
    assert len(named) == 2 and len({re.search(r"Folder (\S+)", row)[1] for row in named}) == 2  # type: ignore[index]
    assert "Folder " not in _words(_rows(app)["State v. Reyes (synthetic)"])


def test_a_closed_case_is_read_again_only_when_something_of_it_changed(tmp_path, monkeypatch):
    app = _app(tmp_path / "cases")
    plain = _made(app.home, "A (synthetic)")  # type: ignore[arg-type]
    locked = _made(app.home, "B (synthetic)", PASS)  # type: ignore[arg-type]
    protect.lock(locked)
    read: list[str] = []
    real = cases_page.read

    def counted(case: cases.Case, *rest: object, **more: object) -> cases_page.Row:
        read.append(case.name[0])
        return real(case, *rest, **more)  # type: ignore[arg-type]

    monkeypatch.setattr(cases_page, "read", counted)

    def reads() -> str:
        read.clear()
        _rows(app)
        return "".join(sorted(read))

    assert [reads(), reads()] == ["AB", ""]
    conn = connect(plain.db)
    conn.executescript("CREATE TABLE touched (x); DROP TABLE touched")
    conn.close()
    assert [reads(), reads()] == ["A", ""]
    encryption.unlock(locked.db, PASS)  # no file of it changed, but it can be read now
    assert [reads(), reads()] == ["B", ""]
    assert "Set-up not finished." in _rows(app)["B (synthetic)"]
    app.open_case(plain)
    assert [reads(), reads()] == ["A", "A"]  # the open one always


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="Windows keeps its own time zone setting")
def test_dates_are_on_this_computers_clock(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        row = cases_page.Row("okafor", OKAFOR, audited="2026-10-13T02:00:00Z", used=1791856800.0)
        facts = _words(cases_page._facts(row, here=False, show_folder=False))
        assert "Audited Oct 12, 2026" in facts and "Last used Oct 12, 2026, 10:00 PM" in facts
        stopped = cases_page.Row("okafor", OKAFOR, audited="2026-10-13T02:00:00Z", partial=True)
        assert "Audit started Oct 12, 2026" in _words(cases_page._facts(stopped, True, False))
    finally:
        monkeypatch.undo()
        time.tzset()


def test_the_first_page_names_the_versions_that_were_tested(tmp_path):
    assert tested.TESTED == {("ufdr", "7.48")}  # change the page's line with the list
    page = _words(_page(_app(tmp_path / "cases")))
    assert "Tested: UFDR report version 7.48 only." in page


def test_a_screen_started_on_one_case_file_shows_that_case_and_makes_no_other(home):
    (case,) = cases.list_cases(home)
    app = App(db_path=case.db, expert="Test Expert", port=PORT, model_check=None)
    for page in (_page(app), _page(app, new="1")):
        words = _words(_main(page))
        assert f"This screen was started on one case database: {case.db}. Start mabillon" in words
        assert "3 claims need you" in words and "Go to this case" in words
        assert "New case" not in words and "Cases folder" not in words and _forms(page) == []
    post(app, "/case/new", **FORM)
    assert "Not made yet: this screen was started on one case database." in _words(_page(app))
    assert cases.list_cases(home) == [case]


def test_the_page_asks_for_the_name_once_when_there_are_cases_already(home):
    app = _app(home, expert=None)
    page = _main(_page(app))
    assert _forms(page) == ["/expert", "/case/open"]  # the name, then the case
    assert "name='expert'" in _page(app, new="1")  # or with the next case
    r = post(app, "/expert", name="Test Expert", next="/cases")
    assert r.header("Location") == "/cases" and _forms(_main(_page(app))) == ["/case/open"]


def test_a_case_nothing_can_be_read_of_is_told_by_its_folder(tmp_path, monkeypatch):
    """Its folder may not be opened: the row names the folder and says nothing on encryption."""
    case = cases.create_case(tmp_path, "Synthetic shut", "expert:Test Expert")
    exists = Path.is_file

    def refused(p: Path) -> bool:
        if p.parent == case.folder:
            raise PermissionError(13, "Permission denied", str(p))
        return exists(p)

    monkeypatch.setattr(Path, "is_file", refused)
    monkeypatch.setattr(cases.Case, "settings", {})
    row = cases_page.read(case, lambda: None)
    assert (row.lock, row.titled, row.opens) == ("", False, False)
    assert "Permission denied" in row.says[0]
    page = get(App(home=tmp_path, port=PORT), "/cases").text
    assert "synthetic-shut" in page and "ncrypted</span>" not in page

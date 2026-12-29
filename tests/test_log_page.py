"""The Audit log page (ui/log_page.py, ui/log_rows.py, ui/log_steps.py): the case's chain of
custody, in steps a person can read.

Putting entries together is for reading only, so most of this holds one promise in many cases:
every entry the log holds is on the page, or one named link away, with its number, its time, what
it stores, its own hash and the hash before it. Synthetic demo case only."""

from __future__ import annotations

import ast
import html
import importlib
import json
import re
import shutil
import sqlite3
import time
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qsl

import pytest

from core import pipeline
from core.casework import cases
from core.contracts import EvidenceStatus
from core.db import connect
from core.enrich.records import KIND_BY_PREFIX
from core.report.fmt import q
from core.report.names import Names
from core.review import actions, audit_log
from eval import demo
from ui import log_page, log_rows, log_steps, log_words
from ui.app import App, Request

ROOT = Path(__file__).resolve().parents[1]
PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}
PAT = "expert:Pat Examiner"
RUN = "run:20270104T150000Z"
SHA = "ab" * 32


@pytest.fixture(scope="module")
def home(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    return demo.cases_dir(root)


@pytest.fixture(scope="module")
def app(home) -> App:
    """The demo case, for tests that only read it."""
    return _open(home)


@pytest.fixture()
def conn(app) -> Iterator[sqlite3.Connection]:
    c = connect(app.case.db)
    yield c
    c.close()


@pytest.fixture()
def made(home, tmp_path) -> Iterator[Made]:
    """A copy of the demo case, for a test that writes entries of its own."""
    shutil.copytree(home, tmp_path / "cases")
    case = Made(_open(tmp_path / "cases"))
    yield case
    case.conn.close()


@pytest.fixture(autouse=True)
def new_york(monkeypatch) -> Iterator[None]:
    """This computer's clock is New York's, whatever machine runs the test."""
    if not hasattr(time, "tzset"):  # Windows: the clock stays as it is
        yield
        return
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def _open(home: Path) -> App:
    app = App(home=home, port=PORT, model_check=None, expert="Pat Examiner")
    (case,) = cases.list_cases(home)
    app.open_case(case)
    return app


class Made:
    """A case whose log a test adds to, each entry a little after the last."""

    def __init__(self, app: App) -> None:
        self.app, self.case = app, app.case
        self.conn = connect(app.case.db)
        self.at = datetime(2027, 1, 4, 15, 0, tzinfo=UTC)  # 10:00:00 AM in New York

    def add(self, action: str, payload: object, actor: str = "system", after: float = 60) -> int:
        self.at += timedelta(seconds=after)
        entry = audit_log.append(self.conn, self.at, actor, action, payload)
        self.conn.commit()
        return entry.seq

    def audit(self, status: str, cloud: bool = False, ended: str | None = None) -> None:
        """An audit in the case's tables: RUN, started now."""
        self.conn.execute(
            "INSERT INTO pipeline_runs (id, started_at_utc, finished_at_utc, status, baker_version,"
            " contracts_version, rule_version, config_json)"
            " VALUES (?, ?, ?, ?, '1', '1', '1', '{}')",
            (RUN, self.at.isoformat(), ended, status),
        )
        name, sha = ("Claude", "api:claude-m") if cloud else ("model-m", SHA)
        self.conn.execute(
            "INSERT INTO model_runs (id, pipeline_run_id, purpose, model_name, model_sha256,"
            " prompt_version, params_json, started_at_utc) VALUES ('mr:t', ?, 'stance', ?, ?, '1',"
            " ?, ?)",
            (RUN, name, sha, json.dumps({"api_model": "claude-m"}), self.at.isoformat()),
        )
        self.conn.commit()

    def claim(self, n: int, total: int = 5, **more: object) -> int:
        return self.add(
            "pipeline.claim",
            {"run_id": RUN, "claim_id": f"C{n:02}", "done": n, "total": total, "manifest": {}}
            | more,
        )

    def cloud(self, refused: str | None = None, answered: bool = True) -> None:
        body = {"model": "claude-m", "messages": [{"role": "user", "content": "The wire goes."}]}
        self.add("cloud.sent", {"attempt": 1, "request": body, "request_sha256": SHA}, after=1)
        if answered:
            answer = {"model": "claude-m", "input_tokens": 1900, "output_tokens": 60}
            self.add("cloud.received", {**answer, "refused": refused}, after=1)

    def page(self, **query: str) -> str:
        return get(self.app, "/log", **query)


def get(app: App, path: str, **query: str) -> str:
    response = app.handle(Request("GET", path, query, dict(HOST)))
    assert response.status == 200, response.header("Location") or response.body[:300]
    return response.body.decode()


def text(markup: str) -> str:
    """HTML as the reader sees it, on one line."""
    markup = re.sub(r"</?(?:p|li|dt|dd|div|ul|ol|summary|h2|h3)\b[^>]*>", " ", markup)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", markup)).split())


def rows(page: str) -> dict[int, str]:
    """The list's rows by their first entry's number, newest first, each as its markup."""
    if "<section class='lg-card'" not in page:
        return {}
    card = page.split("<section class='lg-card'", 1)[1].split("</section>", 1)[0]
    each = re.split(r"(?=<li class='lg-row)", card)[1:]
    return {int(re.search(r"id='[re](\d+)'", row)[1]): row for row in each}  # type: ignore[index]


def shut(row: str) -> str:
    """A row as it reads before it is opened."""
    return text(row.split("<details", 1)[0])


def entries(page: str) -> dict[int, str]:
    """The entries a page prints, by number, each as its markup up to the next one."""
    parts = re.split(r"id='e(\d+)'", page.split("<section class='lg-card'", 1)[1])
    seqs = [int(n) for n in parts[1::2]]
    assert len(seqs) == len(set(seqs))  # an entry is printed once
    return dict(zip(seqs, parts[2::2], strict=True))


def entries_in(row: str) -> set[int]:
    return {int(n) for n in re.findall(r"id='e(\d+)'", row)}


def stored(conn: sqlite3.Connection) -> dict[int, tuple[str, ...]]:
    sql = "SELECT seq, at_utc, actor, action, payload_json, prev_hash, hash FROM audit_log"
    return {seq: tuple(rest) for seq, *rest in conn.execute(sql)}


def found(page: str) -> str:
    """The heading over what a search found, and the line under it."""
    part = page.split("<div class='lg-found'>", 1)[-1].split("<div class='lg-none'>", 1)[-1]
    return text(part.split("<section class='lg-card'", 1)[0].split("<div class='k-read", 1)[0])


# ---------------------------------------------------------------- a sentence for every entry


class _Call(NamedTuple):
    """A call in the code: where it stands, and the function it names, by its module and name."""

    path: Path
    function: ast.FunctionDef
    call: ast.Call
    named: tuple[str, str]

    def kind(self, place: int) -> tuple[ast.expr, int | None]:
        """What the call gives as the kind of entry, as code; and where that stands among the
        arguments of the function around it, when it only passes on what it was given."""
        node = self.call.args[place]
        given = [a.arg for a in self.function.args.args if a.arg != "self"]
        passed = isinstance(node, ast.Name) and node.id in given
        return node, given.index(node.id) if passed else None  # type: ignore[attr-defined]


def _calls(path: Path) -> Iterator[_Call]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = {
        name.asname or name.name: ((x.module or "").rpartition(".")[2], name.name)
        for x in ast.walk(tree)
        if isinstance(x, ast.ImportFrom)
        for name in x.names
    }
    for function in ast.walk(tree):
        for call in ast.walk(function) if isinstance(function, ast.FunctionDef) else ():
            if isinstance(call, ast.Call):
                owner, _, name = ast.unparse(call.func).rpartition(".")
                here = imported.get(name, (path.stem, name))
                there = (imported.get(owner, ("", owner))[1], name)
                yield _Call(path, function, call, here if owner in ("", "self") else there)


def _value(node: ast.expr, names: dict[str, object]) -> set[str]:
    """What a kind of entry written as code is: a word, a constant's name, or one of two."""
    if isinstance(node, ast.IfExp):
        return _value(node.body, names) | _value(node.orelse, names)
    return {eval(compile(ast.Expression(node), "action", "eval"), names)}  # noqa: S307


def _kinds_written(paths: Iterable[Path]) -> set[str]:
    """Every kind of entry the code writes, in whatever function's hands it reaches the log."""
    writes = {("audit_log", "append"): 3}  # a function -> where the kind stands in a call of it
    calls = [c for path in paths for c in _calls(path)]
    known = 0
    while known != len(writes):  # what passes on the kind it was given writes entries too
        known = len(writes)
        for c in calls:
            if c.named in writes and (place := c.kind(writes[c.named])[1]) is not None:
                writes[c.path.stem, c.function.name] = place
    kinds: set[str] = set()
    for c in calls:
        node, passed = c.kind(writes[c.named]) if c.named in writes else (None, None)
        if node is None or passed is not None:
            continue
        module = ".".join(c.path.relative_to(ROOT).with_suffix("").parts)
        names = dict(vars(importlib.import_module(module)))
        for x in ast.walk(c.function):  # constants a function imports for itself
            if isinstance(x, ast.ImportFrom):
                exec(compile(ast.Module([x], []), "import", "exec"), names)  # noqa: S102
        kinds |= _value(node, names)
    return kinds


def test_every_kind_of_entry_the_code_can_write_has_a_sentence() -> None:
    paths = sorted((*(ROOT / "core").rglob("*.py"), *(ROOT / "ui").rglob("*.py")))
    paths = [p for p in paths if "case02" not in str(p)]
    direct = [p.name for p in paths if "INSERT INTO audit_log" in p.read_text(encoding="utf-8")]
    assert direct == ["audit_log.py"]  # every entry goes through audit_log.append
    kinds = _kinds_written(paths)
    assert {"case.create", "cloud.sent", "pipeline.halted", "testability.reject"} <= kinds
    assert kinds == set(log_words.SENTENCES)


# ---------------------------------------------------------------- every entry, whole


def prints_all(page: str, conn: sqlite3.Connection) -> dict[int, tuple[str, ...]]:
    """The page holds every entry of the log, each once and as it is stored."""
    printed, log = entries(page), stored(conn)
    assert set(printed) == set(log)
    for seq, (at, actor, action, payload, before, own) in log.items():
        fold = printed[seq].split("<dl class='lg-raw'>", 1)[1].split("</dl>", 1)[0]
        assert q(payload) in fold, seq
        assert f"<dt>Action</dt><dd class='mono'>{q(action)}</dd>" in fold
        assert f"<dt>By</dt><dd class='mono'>{q(actor)}</dd>" in fold
        assert f"<dt>Time</dt><dd class='mono'>{at}</dd>" in fold
        assert f"<dt>Hash</dt><dd class='mono'>{own}</dd>" in fold
        assert (before or "None: this is the first entry.") in fold
    return log


def test_a_log_of_every_kind_prints_each_entry_once_whole(made) -> None:
    """Whatever an entry holds, and however it is put together with others."""
    for action in log_words.SENTENCES:
        if action != "evidence.decide":  # each needs its row in the case; the demo holds many
            made.add(action, {"run_id": "none"}, PAT if made.at.minute % 2 else "system")
    made.add("a.kind.of.later", {"claim_id": "C01", "note": "deleted <b>leader</b>"})
    made.add("claim.add", ["not", "an", "object"])
    made.add("claim.add", None)
    page = made.page(all="1", views="1")
    last = max(prints_all(page, made.conn))
    # one of a kind nobody knows, or that holds no fields, shows its data in the row
    said = {seq: shut(row) for seq, row in rows(page).items()}
    assert 'a.kind.of.later {"claim_id": "C01", "note": "deleted <b>leader</b>"}' in said[last - 3]
    assert 'claim.add ["not", "an", "object"]' in said[last - 2]
    assert "claim.add null" in said[last - 1]


def _fields() -> set[str]:
    """Every name under which the page's modules read an entry's data."""
    read = set()
    for module in (log_words, log_steps, log_rows):
        for call in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf-8"))):
            words = call.args if isinstance(call, ast.Call) else []
            read |= {str(w.value) for w in words if isinstance(w, ast.Constant)}
    return {name for name in read if name.isidentifier()}


def test_data_of_another_shape_never_keeps_the_log_from_opening(made) -> None:
    """What an entry holds may be older or odder than the sentences expect: it is on the page
    all the same, in its step, by itself, and in a search."""
    fields = _fields()
    assert {"claims", "evidence_id", "finished_at_utc", "left_out", "total"} <= fields
    odd = (None, True, 7, 1.5, "", "the leader", "0001-01-01T00:00:00Z", [7], [["a"]], {"a": 7})
    for value in odd:
        for action in log_words.SENTENCES:
            made.add(action, dict.fromkeys(fields, value), PAT)
    page = made.app._page()  # drawn without the app, which wants a row for every decision
    log = prints_all(log_page.log_page(made.conn, page, True, True), made.conn)
    for find in (f"1-{max(log)}", "the leader", "C16"):
        assert "<section class='lg-card'" in log_page.log_page(made.conn, page, True, True, find)


def test_the_older_steps_follow_until_every_entry_was_shown(app, conn, monkeypatch) -> None:
    monkeypatch.setattr(log_page, "NEWEST", 30)
    monkeypatch.setattr(log_page, "NEARLY", 10)
    for views in ({}, {"views": "1"}):
        log = stored(conn)
        wanted = {seq for seq, x in log.items() if views or x[2] != "view"}
        seen: list[int] = []
        before = None
        for _ in range(12):
            page = get(app, "/log", **views, **({"before": before} if before else {}))
            seen += entries(page)
            assert before is None or f"This page starts before entry {before}. " in text(page)
            older = re.search(r"<a class='button' href='([^']+)'>Older (?:steps|entries)</a>", page)
            if older is None:
                break
            query = dict(parse_qsl(html.unescape(older[1]).partition("?")[2]))
            before = query.pop("before")
            assert query == views  # the pages opened stay in the list, or out of it
        assert before is not None and len(seen) == len(set(seen))
        assert wanted <= set(seen)  # and the pages opened by this very test, with views


def test_a_step_with_more_entries_than_a_page_prints_says_where_the_rest_are(
    made, monkeypatch
) -> None:
    monkeypatch.setattr(log_rows, "ROOM", 4)
    first = made.add("claim.add", {"claim_id": "X00", "text": "A claim."}, PAT, after=1)
    for n in range(1, 7):
        made.add("claim.add", {"claim_id": f"X{n:02}", "text": "A claim."}, PAT, after=1)
    row = rows(made.page())[first]
    assert "Added 7 claims: X00 to X06." in shut(row)
    assert set(entries(made.page())) >= set(range(first, first + 4))
    assert "3 more entries of this step." in text(row)
    assert f"<a href='/log?q={first + 4}-{first + 6}'>List them</a>" in row
    listed = entries(made.page(q=f"{first + 4}-{first + 6}"))
    assert set(listed) == {first + 4, first + 5, first + 6}
    assert set(entries(made.page(all="1"))) >= set(range(first, first + 7))


# ---------------------------------------------------------------- the demo, as it reads


def test_the_demo_reads_in_steps(app) -> None:
    said = [shut(row) for row in rows(get(app, "/log")).values()]
    for step in (
        "Mabillon demo setup Added the exhibit Government Exhibit 4 (synthetic demo). Mabillon "
        "searched item1.xlsx and item2.xlsx for its messages: 2 of 2 found.",
        "Mabillon Re-ran the verdicts by the rules. From the decisions so far; no model ran. Asked "
        "for by Mabillon demo setup.",
        "Demo examiner (scripted from the demo claims) Accepted 1 record on D02. “Scripted demo "
        "review: the record the demo claim describes, read the same way.”",
        "Demo expert (scripted from the answer key) Dismissed 6 records on C20, in 8 decisions.",
        "Mabillon demo setup Confirmed who used each phone, 2 stipulations.",
        "Mabillon demo setup Added 23 claims: C01 to C20 and D01 to D03.",
        "Mabillon demo setup Added the file item1.xlsx. Mabillon read 1,031 messages, 18 calls and "
        "8 contacts from it.",
        "Mabillon demo setup Added the government's document, ",
        "Mabillon demo setup Created the case ",
    ):
        assert any(step in s for s in said), step
    # a person reads names; how the log spells an actor is in the entry as it is stored
    assert not [s for s in said if "expert:" in s or "system" in s]


def test_an_audit_is_one_row_with_its_own_times_and_what_it_left_undone(app, conn) -> None:
    page = get(app, "/log")
    started, ended = conn.execute(
        "SELECT started_at_utc, finished_at_utc FROM pipeline_runs WHERE id NOT IN (SELECT"
        " json_extract(payload_json, '$.run_id') FROM audit_log WHERE action = 'pipeline.run'"
        " AND json_extract(payload_json, '$.mode') = 'rules_only')"
    ).fetchone()
    (row,) = [r for r in rows(page).values() if "Audited 23 claims" in shut(r)]
    at = f"{started[:10]} {started[11:19]}"
    assert at in shut(row) and ended[11:19] in shut(row)
    assert "No model ran: this demo's labels were scripted." in shut(row)
    assert "No check settles D03." in shut(row)
    assert re.search(
        r"C04.* not labeled: a check of the records had already contradicted", shut(row)
    )
    assert re.search(
        r"\d+ extra searches looked for anything that speaks against a claim", shut(row)
    )
    # its last entry was written when it ended and carries the time it started
    inside = text(row.split("<details", 1)[1])
    assert "Finished the audit. This entry carries the time the audit started, " in inside
    assert "It ended at " in inside
    # the search that reads what each file covers counts files, never records
    assert re.search(
        r"Checked what the files behind it cover: \d files? may not hold every", inside
    )
    # what a person did while it ran is said to be theirs, and has a row of its own
    accepted = re.search(r"A person accepted it. <a href='#e(\d+)'>This entry has its own", row)
    assert accepted and f"id='e{accepted[1]}'" in page and int(accepted[1]) not in entries_in(row)


def test_each_decision_names_its_record_and_the_part_of_the_claim(app, conn) -> None:
    page = get(app, "/log")
    printed = entries(page)
    judged = conn.execute(
        "SELECT l.seq, e.record_id, s.file_name, e.locator, a.text FROM audit_log l"
        " JOIN evidence_items e ON e.id = json_extract(l.payload_json, '$.evidence_id')"
        " JOIN sources s ON s.id = e.source_id JOIN assumptions a ON a.id = e.assumption_id"
        " WHERE l.action = 'evidence.decide'"
    ).fetchall()
    names = Names(conn)
    assert len(judged) > 40
    for seq, record_id, file_name, locator, part in judged:
        line = text(printed[seq].split("<details", 1)[0])
        sheet, _, row = locator.partition("!")
        kind = KIND_BY_PREFIX[record_id.partition(":")[0]].capitalize()
        assert f"{kind}, {file_name}, {sheet} row {row.partition('#')[0]}" in line
        assert text(names.html(part)) in line, (seq, part)
    # with the columns named once a row
    assert page.count("The part of the claim it was judged for") == len(
        [r for r in rows(page).values() if re.search("(Accepted|Dismissed) .* on ", shut(r))]
    )


def test_the_steps_and_the_pages_opened_are_counted_as_they_are_listed(app, conn) -> None:
    get(app, "/claims")
    kinds = [action for _, _, action, *_ in stored(conn).values()]
    views = kinds.count("view") + 1  # and the log itself, now opened
    page = get(app, "/log", views="1")
    n = len(kinds) - kinds.count("view")
    assert f">Steps {n}</a>" in page and f">With pages opened {n + views}</a>" in page
    assert "<a href='/log?views=1' aria-current='true'>With pages opened" in page
    assert f"among its {n + views} entries." in text(page)
    assert "How long each page was open is under Examiner activity." in text(page)
    assert "Pat Examiner Opened " in shut(next(iter(rows(page).values())))
    assert "Opened" not in " ".join(map(shut, rows(get(app, "/log")).values()))


# ---------------------------------------------------------------- the check of the log


def _tampered(made) -> sqlite3.Connection:  # noqa: ANN001
    made.conn.execute("DROP TRIGGER audit_log_no_update")
    made.conn.execute(
        'UPDATE audit_log SET payload_json = \'{"edited": "outside"}\' WHERE seq = 40'
    )
    made.conn.commit()
    return made.conn


def test_a_broken_chain_is_an_alert_with_what_to_do_and_nothing_says_intact(made) -> None:
    page = made.app._page()
    broken = log_page.log_page(_tampered(made), page, False)
    alert = broken.split("<div class='flash err lg-broken' role='alert'>", 1)[1].split("</div>")[0]
    assert "The log is not intact: its hash chain failed verification." in text(alert)
    assert "The log was changed outside Mabillon." in alert
    assert "The first entry that does not fit is entry 40." in alert
    assert "cannot be opened for review or reported" in alert and "Restore the case" in alert
    assert broken.index("role='alert'") < broken.index("class='lg-card'")
    assert "The log is intact" not in broken and "no changed, missing or moved" not in broken
    # an entry that is still there proves nothing in a log that fails its check
    own = made.conn.execute("SELECT hash FROM audit_log WHERE seq = 20").fetchone()[0]
    told = found(log_page.log_page(made.conn, page, False, find=own))
    assert "This is the hash of entry 20" in told
    assert "The log failed its check, so finding the entry here proves nothing." in told
    # and in the app no page of the case opens at all
    response = made.app.handle(Request("GET", "/log", {}, dict(HOST)))
    assert response.header("Location") == "/cases" and made.app.case is None


# ---------------------------------------------------------------- finding


@pytest.mark.parametrize(
    ("typed", "says"),
    [
        *[(t, "are about C16") for t in ("C16", "c16", "claim C16", "Claim c16")],
        *[(t, "are about C05 ") for t in ("C5", "c005", "claim C5")],
        *[(t, "Entry 100") for t in ("100", "#100", "entry 100", "Entry #100")],
        *[(t, "Entries 98 to 101") for t in ("98-101", "101 to 98", "entries 98–101")],
        ("98 and 99", "Entries 98 and 99"),
        ("8765432", "No step holds “8765432” No entry has this number: the newest is entry "),
        ("9000-9001", "No entry has these numbers The newest is entry "),
        ("ab" * 32, "No entry has this hash Check that all 64 characters were pasted."),
        ("ab" * 6, "To look for a hash, paste all 64 characters of it."),
        ("no such words", "No step holds “no such words” Looked in what the "),
        ('"100"', "hold “100”"),
        ("“signed  answer key”", "steps hold “signed answer key” Show all steps Looked in what "),
        ("dismissed demo expert", "steps hold the words “dismissed demo expert” "),
        ("dismissed demo expert", "No step holds them side by side. Looked in what each step"),
        ('"', 'No step holds “"”'),
    ],
)
def test_a_search_says_how_it_was_read(app, typed, says) -> None:
    page = get(app, "/log", q=typed)
    assert says in found(page)
    assert f"value='{html.escape(typed)}'" in page or f'value="{html.escape(typed)}"' in page


def test_a_claim_is_found_with_every_step_about_it(app, conn) -> None:
    page = get(app, "/log", q="C16")
    log = stored(conn)
    words = conn.execute("SELECT text FROM claims WHERE id = 'C16'").fetchone()[0]
    named = {
        seq
        for seq, (_, _, action, payload, *_) in log.items()
        if action != "view"
        and re.search(r'"claim_id": "C16"|ev:asm:C16:|vd:C16@', payload)
        # the audit's last entry lists every claim; the entry of each claim is what is about it
        and action != "pipeline.run"
    }
    assert len(named) > 4 and set(entries(page)) == named
    told = found(page)
    assert told.startswith(f"{len(named)} of ") and words in told
    assert "<a href='/claim?id=C16'>" in page and "<a href='/log'>Show all steps</a>" in page
    # a page of it that was opened is found too, once the pages opened are asked for
    get(app, "/claim", id="C16")
    assert "Opened claim C16." in text(get(app, "/log", q="C16", views="1"))


def test_a_claim_is_found_by_the_paragraph_the_screen_calls_it_by(made) -> None:
    (para,) = made.conn.execute("SELECT id FROM govdoc_paragraphs LIMIT 1 OFFSET 4").fetchone()
    cid = f"claim:{para}:2"
    made.conn.execute(
        "INSERT INTO claims (id, paragraph_id, text, claim_type, status, model_run_id)"
        " SELECT ?, ?, text, claim_type, 'accepted', NULL FROM claims LIMIT 1",
        (cid, para),
    )
    seq = made.add("claim.add", {"claim_id": cid, "text": "A claim."}, PAT)
    name = re.search(r"Added (¶\S+): A claim\.", shut(rows(made.page())[seq]))[1]  # type: ignore[index]
    for typed in (name, name.removeprefix("¶"), f"claim {name}"):
        assert seq in entries(made.page(q=typed)), typed
    assert cid not in shut(rows(made.page())[seq])


def test_a_hash_from_a_saved_report_finds_its_entry_open(app, conn) -> None:
    log = stored(conn)
    file_sha = conn.execute("SELECT sha256 FROM sources WHERE id = 'item1'").fetchone()[0]
    own = log[50][5]
    # as it is copied from the report: with its full stop, or broken over two lines
    for typed in (own, own.upper(), f" {own[:32]} {own[32:]}\n", f"Last hash {own}."):
        page = get(app, "/log", q=typed)
        assert "This is the hash of entry 50" in found(page)
        assert "nothing up to entry 50 has changed since that hash was printed." in found(page)
        assert set(entries(page)) == {50} and "<details open>" in rows(page)[50]
    # a hash an entry stores, such as a file's, is not taken for an entry's own
    told = found(get(app, "/log", q=file_sha))
    assert "hold this hash" in told and "It is no entry's own hash" in told


def test_an_entry_asked_for_by_number_is_shown_even_when_it_is_a_page_opened(app, conn) -> None:
    get(app, "/timeline")
    seq = max(s for s, x in stored(conn).items() if x[2] == "view")
    page = get(app, "/log", q=str(seq))
    assert set(entries(page)) == {seq} and "Opened Timeline." in text(page)
    assert f"<a href='/log?q={seq - 5}-" in page  # the way to the entries around it


def test_the_words_of_a_search_are_counted_and_never_stored(app, conn) -> None:
    get(app, "/log", q="a name nobody else should read")
    _, (*_, payload, _, _) = max(stored(conn).items())
    assert json.loads(payload)["query_left_out"] == 1 and "nobody" not in payload


def test_a_search_or_a_name_with_a_word_the_tool_never_says_still_opens(made) -> None:
    made.add("person.add", {"person_id": "p:x", "name": "Leader <b>Deleted</b>"}, "expert:Leader")
    made.add("case.import", {"source_id": "s9", "original_name": "deleted chats.xlsx"}, PAT)
    page = made.page()
    said = [shut(row) for row in rows(page).values()]
    assert "Leader Added the person Leader <b>Deleted</b>." in said[1]
    assert "Added the file deleted chats.xlsx to the case." in said[0]
    assert "<b>Deleted</b>" not in page
    for typed in ("deleted", "leader", "guilty", "<b>innocent</b>"):
        assert "<b>innocent" not in made.page(q=typed)


# ---------------------------------------------------------------- files, exhibits and people


def test_a_refused_import_says_it_was_taken_back_and_why(made) -> None:
    first = made.add("import", {"source_id": "s7", "file_name": "a.pdf", "counts": {}}, after=1)
    made.add("import.format", {"source_id": "s7", "notice": "Not tested."}, after=0)
    made.add("import.rows", {"source_id": "s7", "tables": {}}, after=0)
    why = "refused on import: a.pdf holds no Cellebrite report tables, so nothing was imported"
    made.add("case.remove_file", {"source_id": "s7", "file_name": "a.pdf", "reason": why}, PAT, 0)
    row = rows(made.page())[first]
    assert shut(row).endswith(
        "Pat Examiner Took the file a.pdf back out: Mabillon could not use it. a.pdf holds no "
        "Cellebrite report tables, so nothing was imported"
    )
    assert f"Entries {first} to {first + 3}" in text(row) and len(entries_in(row)) == 4


def test_a_file_that_takes_the_id_of_one_taken_out_keeps_its_own_name(made) -> None:
    def add(name: str) -> int:
        first = made.add("import", {"source_id": "item9", "file_name": name}, after=1)
        made.add("import.rows", {"source_id": "item9", "tables": {}}, after=0)
        made.add("case.import", {"source_id": "item9", "original_name": name}, PAT, 0)
        return first

    one = add("first.xlsx")
    out = made.add(
        "case.remove_file",
        {"source_id": "item9", "file_name": "first.xlsx", "reason": "The wrong export."},
        PAT,
    )
    two = add("second.xlsx")
    drawn = rows(made.page())
    assert "Added the file first.xlsx." in shut(drawn[one])
    assert "stored from first.xlsx" in text(drawn[one])
    assert "“The wrong export.”" in shut(drawn[out])
    assert "Added the file second.xlsx." in shut(drawn[two])
    assert "stored from second.xlsx" in text(drawn[two])


def test_an_import_that_stopped_is_not_joined_by_the_next_one(made) -> None:
    one = made.add("import", {"source_id": "item9", "file_name": "a.xlsx"}, after=1)
    two = made.add("import", {"source_id": "item9", "file_name": "a.xlsx"}, after=90000)
    made.add("case.import", {"source_id": "item9", "original_name": "a.xlsx"}, PAT, 0)
    drawn = rows(made.page())
    assert entries_in(drawn[one]) == {one} and "Read a.xlsx." in shut(drawn[one])
    assert entries_in(drawn[two]) == {two, two + 1}


def test_exhibits_searched_again_are_a_step_of_their_own(made) -> None:
    (exhibit,) = [
        json.loads(p)["exhibit_id"]
        for _, _, action, p, *_ in stored(made.conn).values()
        if action == "exhibit_add"
    ]
    looked = {"excerpts_found": 1, "excerpts_not_found": 1, "source_ids": ["item1"]}
    one = made.add("exhibit_match", {"exhibit_id": exhibit, **looked})
    alone = shut(rows(made.page())[one])
    assert (
        "Searched item1.xlsx for the messages in Government Exhibit 4 (synthetic demo): " in alone
    )
    assert "1 of 2 found, 1 not found in those files." in alone
    two = made.add("exhibit_match", {"exhibit_id": exhibit, **looked})
    made.add("exhibit_match", {"exhibit_id": "exh:other", **looked}, after=0)
    row = rows(made.page())[two]
    assert "Searched item1.xlsx again for the messages in 2 exhibits." in shut(row)
    assert text(row).count("1 of 2 found, 1 not found in those files.") == 2


def test_decisions_join_only_what_one_person_did_in_one_go(made) -> None:
    found_ = made.conn.execute("SELECT id FROM evidence_items WHERE id LIKE 'ev:asm:C16:%'")
    items = sorted(i for (i,) in found_)[:3]
    assert len(items) == 3

    def decide(item: str, who: str = PAT, reason: str = "Read it.", after: float = 5) -> int:
        made.at += timedelta(seconds=after)
        actions.decide_evidence(
            made.conn, item, EvidenceStatus.DISMISSED, who, reason, clock=lambda: made.at
        )
        return max(stored(made.conn))

    together = decide(items[0])
    decide(items[1])
    other_reason = decide(items[2], reason="Another message.")
    other_person = decide(items[0], "expert:Ada Lane", reason="Another message.")
    later = decide(items[1], "expert:Ada Lane", reason="Another message.", after=3600)
    drawn = rows(made.page())
    assert "Pat Examiner Dismissed 2 records on C16. “Read it.”" in shut(drawn[together])
    assert "Pat Examiner Dismissed 1 record on C16. “Another " in shut(drawn[other_reason])
    assert "Ada Lane Dismissed 1 record on C16. “Another " in shut(drawn[other_person])
    assert "Ada Lane Dismissed 1 record on C16. “Another " in shut(drawn[later])


def test_reading_the_document_for_claims_is_one_step_and_uses_nothing(made) -> None:
    made.conn.execute(
        "INSERT INTO model_runs (id, purpose, model_name, model_sha256, prompt_version,"
        " params_json, started_at_utc) VALUES ('mr:p', 'claims', 'model-m', ?, '1', '{}', ?)",
        (SHA, made.at.isoformat()),
    )
    first = max(stored(made.conn)) + 1
    title, _, two, *_ = [
        pid for (pid,) in made.conn.execute("SELECT id FROM govdoc_paragraphs ORDER BY para_no")
    ]
    read = ((title, []), (two, ["X03", "Y01"]), ("para:gone", ["X01", "X02"]))
    for part, claims in read:
        held = {"model_run_id": "mr:p", "paragraphs": [part], "claims": claims, "drops": [{}]}
        made.add("claims.proposed", held)
    told = shut(rows(made.page())[first])
    assert (  # the claims in the document's order, whatever order they were proposed in
        "Mabillon Read 3 paragraphs of the government's document and proposed 4 claims: X01 to X03 "
        "and Y01. Nothing is used until a person accepts it. Model: model-m, on this computer."
    ) in told
    # each entry says which paragraph it is about, and names what came of it
    inside = text(rows(made.page())[first])
    of = "of the government's document and proposed"
    assert f"Read unnumbered text 1 {of} no claim." in inside
    assert f"Read ¶2 {of} 2 claims: X03 and Y01. Nothing is used until a person " in inside
    assert f"Read 1 paragraph {of} 2 claims: X01 and X02." in inside  # no longer in the case
    assert inside.count("1 answer left out. The stored entry says why.") == 3


def test_a_re_run_names_the_verdicts_it_kept_for_a_person(made) -> None:
    for claim in ("C05", "C07"):
        kept = {"verdict_id": f"vd:{claim}@run:x", "verdict": "unproven", "confirmed_by": PAT}
        made.add("verdict.carry", kept, "system", 0)
    last = made.add(
        "pipeline.run", {"run_id": "run:x", "mode": "rules_only", "requested_by": PAT}, after=0
    )
    row = rows(made.page())[last - 2]
    assert "Re-ran the verdicts by the rules." in shut(row) and "Asked for by Pat" in shut(row)
    assert "Kept 2 verdicts a person had confirmed or overridden: C05 and C07." in shut(row)
    assert "Decided by Pat Examiner: unproven." in text(row) and len(entries_in(row)) == 3


def test_what_is_no_longer_in_the_case_is_said_to_be_gone(made) -> None:
    gone = "claim:para:0123456789abcdef:1:7:2"  # an id no reader has seen
    one = made.add("claim.add", {"claim_id": "Z09", "text": "A claim."}, PAT)
    two = made.add("claim.move", {"claim_id": gone, "from": 2, "to": 1}, PAT)
    made.add("evidence.decide.later", {})
    drawn = rows(made.page())
    assert "Added Z09 (no longer in this case): A claim." in shut(drawn[one])
    assert "Moved a claim no longer in this case from place 2 to place 1" in shut(drawn[two])
    assert "0123456789abcdef" not in shut(drawn[two]) and gone in drawn[two]


# ---------------------------------------------------------------- audits, however they went


def test_an_audit_still_running_says_so(made) -> None:
    made.audit("running")
    first = made.claim(1)
    made.add("view", {"page": "/run", "session": "s"}, PAT, 1)
    moved = made.add("claim.move", {"claim_id": "C09", "from": 9, "to": 8}, PAT, 1)
    made.claim(2)
    drawn = rows(made.page())
    assert "Mabillon Audited 2 of 5 claims: C01 and C02. The audit is running." in shut(
        drawn[first]
    )
    assert "Model: model-m, on this computer." in shut(drawn[first])
    assert "Moved C09 from place 9 to place 8 in the list." in shut(drawn[moved])
    # the entries of others between its own are told where they stand
    inside = text(drawn[first])
    assert "Not part of this step: 1 page opened and 1 step taken while it ran." in inside
    assert entries_in(drawn[first]) == {first, first + 3}


@pytest.mark.parametrize(
    ("error", "stopped", "words"),
    [
        (
            f"stopped by {PAT} after 2 of 5 claims",
            True,
            "Pat Examiner stopped the audit after 2 of ",
        ),
        ("ValueError: no labels", False, "The audit stopped before it finished: ValueError: no "),
    ],
)
def test_an_audit_that_did_not_finish_says_who_or_what_stopped_it(
    made, error, stopped, words
) -> None:
    start = made.at
    made.audit("stopped" if stopped else "failed", ended=(start + timedelta(minutes=5)).isoformat())
    first = made.claim(1)
    made.claim(2)
    entry = {"run_id": RUN, "error": error, "stopped": stopped}
    audit_log.append(made.conn, start, "system", "pipeline.halted", entry)  # with its start
    made.conn.commit()
    told = shut(rows(made.page())[first])
    assert f"Audited 2 of 5 claims: C01 and C02. {words}" in told
    assert "10:00:00 to 10:05:00 AM 2027-01-04 15:00:00 to 15:05:00 UTC" in told or not hasattr(
        time, "tzset"
    )


def test_an_audit_cut_off_with_mabillon_ends_with_its_last_entry(made) -> None:
    """The app closed while the audit waited for the cloud model, and opened again two days later:
    the audit is not two days long, and the request it waited on is still its own."""
    made.audit("running", cloud=True)
    first = made.claim(1)
    made.cloud(answered=False)
    later = made.at + timedelta(days=2)
    pipeline.mark_stale_runs_stopped(made.conn, clock=lambda: later)
    drawn = rows(made.page())
    told = shut(drawn[first])
    assert "Audited 1 of 5 claims: C01. The audit did not finish." in told
    assert "2027-01-04 15:00:00 to 15:01:01 UTC" in told
    assert "Model: claude-m, in the cloud, through Anthropic." in told
    assert (
        "1 request to the cloud model, stored word for word. The request has no answer in the log."
        in text(drawn[first])
    )
    assert "Found an audit that had not finished when Mabillon last closed" in shut(
        drawn[first + 2]
    )
    days = re.findall(r"<h3 class='lg-day'>([^<]+)</h3>", made.page())
    assert days[:2] == ["Wednesday, January 6, 2027", "Monday, January 4, 2027"]


def test_the_requests_of_an_audit_are_told_by_number_and_all_one_link_away(made) -> None:
    made.audit("running", cloud=True)
    first = max(stored(made.conn)) + 1
    for n in (1, 2):
        made.cloud()
        made.cloud(refused="the answer was cut off" if n == 2 else None)
        made.claim(n)
    page = made.page()
    row = rows(page)[first]
    both = "2 requests to the cloud model, each stored word for word, and 2 answers. List them."
    assert text(row).count(both) == 2 and "no answer" not in text(row)
    assert entries_in(row) == {first + 4, first + 9}  # the claims, not the requests
    assert "The wire goes." not in page
    listed = made.page(q=f"{first}-{first + 3}")
    assert f"<a href='/log?q={first}-{first + 3}'>List them</a>" in row
    assert set(entries(listed)) == set(range(first, first + 4)) and "The wire goes." in listed
    assert "Sent a request to claude-m." in text(listed)
    # on one page with everything, the same entries are printed whole, and say what they are
    every = made.page(all="1")
    assert entries_in(rows(every)[first]) == set(range(first, first + 10))
    inside = text(rows(every)[first])
    assert inside.count("Received the answer from claude-m: 1,900 tokens read, 60 written.") == 3
    assert inside.count("Did not use the answer from claude-m: the answer was cut off.") == 1


def test_a_request_is_matched_with_its_answer_whatever_stands_between_them(made) -> None:
    """The examiner opens pages while the cloud model answers: a request whose answer came after
    one is never said to have none."""
    made.audit("running", cloud=True)
    first = max(stored(made.conn)) + 1
    made.cloud(answered=False)  # the answer to it is the entry after the page opened
    made.add("view", {"page": "/claims", "session": "s"}, PAT, after=1)
    answer = {"model": "claude-m", "input_tokens": 9, "output_tokens": 1, "refused": None}
    made.add("cloud.received", answer, after=1)
    made.cloud(answered=False)  # tried again: this one has no answer
    made.cloud()
    made.claim(1)
    inside = text(rows(made.page())[first])
    assert "C01 1 request to the cloud model, stored word for word. Show it." in inside
    assert (
        "2 requests to the cloud model, each stored word for word, and 2 answers, 1 of them to an "
        "earlier request. 1 request has no answer in the log." in inside
    )
    assert inside.count("no answer") == 1
    made.add("cloud.sent", {"attempt": 1, "request": {}, "request_sha256": SHA})
    made.add("view", {"page": "/claims", "session": "s"}, PAT, after=1)
    made.add("cloud.received", answer, after=1)
    made.cloud(answered=False)  # the network went, and the audit with it
    made.claim(2)
    assert (
        "1 request to the cloud model, stored word for word, and 1 answer, to an earlier request. "
        "The request has no answer in the log." in text(made.page())
    )


def test_a_search_counts_the_requests_it_does_not_list(made) -> None:
    made.audit("running", cloud=True)
    made.cloud(refused="the wire goes nowhere")
    made.cloud()
    made.claim(1)
    page = made.page(q="wire goes")
    assert (
        "No step holds “wire goes”" in found(page)
        and "Not listed here: 2 requests to the cloud model and 1 answer from it that hold it. "
        "List the requests or the answer."
        in found(page)
    )
    for action, n in (("cloud.sent", 2), ("cloud.received", 1)):
        assert f"<a href='/log?q={action}%20wire%20goes'>the " in page
        listed = made.page(q=f"{action} wire goes")
        assert len(entries(listed)) == n and "he wire goes" in listed
    # words that no request holds side by side are not said to be in one
    assert "Not listed here" not in found(made.page(q="goes nowhere, wire"))
    assert "1 answer from the cloud model that holds the words. List the answer." in found(
        made.page(q="nowhere wire")
    )
    assert "2 requests to the cloud model that hold it. List the requests." in found(
        made.page(q='"The wire goes."')
    )


def test_a_request_logged_while_a_search_reads_the_log_waits_for_the_next_page(
    made, monkeypatch
) -> None:
    """A search reads the log a second time, for what the requests hold; an audit goes on."""
    made.audit("running", cloud=True)
    made.cloud()
    first = log_steps.entries

    def and_one_more(conn: sqlite3.Connection) -> list[log_steps.Entry]:
        log = first(conn)
        made.cloud()
        return log

    monkeypatch.setattr(log_steps, "entries", and_one_more)
    assert "1 request to the cloud model that holds it. List the request." in found(
        made.page(q="wire goes")
    )
    assert "2 requests to the cloud model that hold it" in found(made.page(q="wire goes"))


def test_requests_with_no_job_to_name_are_still_a_step(made) -> None:
    first = max(stored(made.conn)) + 1
    made.cloud()
    made.cloud(answered=False)
    told = shut(rows(made.page())[first])
    assert "Mabillon Sent 2 requests to the cloud model. 1 answer came back." in told
    assert "it is still at work, or it stopped with Mabillon." in told
    assert set(entries(made.page(all="1"))) >= {first, first + 1, first + 2}


# ---------------------------------------------------------------- a short log, and a long one


def test_a_new_case_holds_one_step_and_an_empty_log_says_what_will_come(tmp_path) -> None:
    app = App(home=tmp_path / "cases", port=PORT, model_check=None, expert="Pat Examiner")
    form = {"token": app.token, "name": "Synthetic new case"}
    app.handle(Request("POST", "/case/new", {}, dict(HOST), form))
    page = get(app, "/log")
    (row,) = rows(page).values()
    assert shut(row).endswith("Pat Examiner Created the case Synthetic new case.")
    assert (
        ">Steps 1</a>" in page and "Older steps" not in page and "Hash of the entry before" in page
    )
    assert "None: this is the first entry." in page
    # a page older than the first entry leads back
    assert "Nothing here is older than entry 1" in get(app, "/log", before="1")
    # a log with nothing in it, which only another program could make
    bare = sqlite3.connect(":memory:")
    bare.executescript((ROOT / "core" / "schema.sql").read_text(encoding="utf-8"))
    for find, before in (("", 0), ("5", 0), ("C16", 9)):
        empty = text(log_page.log_page(bare, app._page(), False, False, find, before))
        assert "No step has been taken in this case yet" in empty
        assert "among its 0 entries" in empty
    bare.close()


def test_pages_opened_before_a_name_was_given_say_so(home, tmp_path) -> None:
    shutil.copytree(home, tmp_path / "cases")
    app = App(home=tmp_path / "cases", port=PORT, model_check=None)
    (case,) = cases.list_cases(tmp_path / "cases")
    app.open_case(case)
    get(app, "/claims")
    row = next(iter(rows(get(app, "/log", views="1")).values()))
    assert "No name entered Opened 2 pages: Claims and Audit log." in shut(row)


def test_a_long_log_is_read_with_as_many_queries_as_a_short_one(made) -> None:
    """One query for each kind of thing: twenty thousand decisions must not take twenty thousand."""
    page = made.app._page()

    def queries() -> int:
        asked: list[str] = []
        made.conn.set_trace_callback(asked.append)
        log_page.log_page(made.conn, page, True, True)
        made.conn.set_trace_callback(None)
        return len(asked)

    short = queries()
    items = [i for (i,) in made.conn.execute("SELECT id FROM evidence_items ORDER BY id")]
    part, account, person = made.conn.execute(
        "SELECT g.id, a.id, p.id FROM govdoc_paragraphs g, accounts a, persons p LIMIT 1"
    ).fetchone()
    for n in range(200):
        for action, entry in (
            ("evidence.decide", {"evidence_id": items[n % len(items)], "reason": f"Again, {n}."}),
            ("evidence.decide", {"evidence_id": f"ev:asm:C05:t:h|msg:file{n}:Chats!{n}|h"}),
            ("claims.proposed", {"paragraphs": [part], "claims": ["C05", "C16"]}),
            ("import.rows", {"source_id": f"file{n}"}),
            ("identity.decide", {"link_id": f"link:{account}|{person}", "note": f"{n}"}),
            ("view", {"page": "/evidence", "record_id": f"msg:file{n}:Chats!{n}"}),
        ):
            audit_log.append(made.conn, made.at + timedelta(seconds=n), PAT, action, entry)
    made.conn.commit()
    assert queries() <= short + 16  # the entries and the decisions are read 500 at a time


def test_the_page_that_holds_every_step_of_a_long_log_says_it_is_long(app, monkeypatch) -> None:
    monkeypatch.setattr(log_page, "NEWEST", 40)
    assert "takes a while to open" not in get(app, "/log")
    monkeypatch.setattr(log_page, "MANY", 100)
    assert "That page is long and takes a while to open." in get(app, "/log")
    every = get(app, "/log", all="1")
    assert "<a href='/log'>Show the newest only</a>" in every and "Older steps" not in every


# ---------------------------------------------------------------- names and steps, on their own


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="the clock is this machine's")
def test_a_step_says_when_on_this_computers_clock_and_in_utc() -> None:
    def said(start: str, end: str) -> str:
        return text(log_rows._when(log_steps.moment(start), log_steps.moment(end), start))

    noon = "2027-01-04T16:59:58Z"
    assert said(noon, "2027-01-04T16:59:58.9Z") == "11:59:58 AM 2027-01-04 16:59:58 UTC"
    assert said(noon, "2027-01-04T16:59:59Z") == (
        "11:59:58 to 11:59:59 AM 2027-01-04 16:59:58 to 16:59:59 UTC"
    )
    assert said(noon, "2027-01-04T17:00:01Z") == (
        "11:59:58 AM to 12:00:01 PM 2027-01-04 16:59:58 to 17:00:01 UTC"
    )
    # past midnight here, or only in UTC
    assert said(noon, "2027-01-06T05:00:01Z") == (
        "Jan 4, 11:59:58 AM to Jan 6, 12:00:01 AM 2027-01-04 16:59:58 to 2027-01-06 05:00:01 UTC"
    )
    assert said("2027-01-04T23:59:59Z", "2027-01-05T00:00:01Z") == (
        "6:59:59 to 7:00:01 PM 2027-01-04 23:59:59 to 2027-01-05 00:00:01 UTC"
    )
    # an end before its start is a clock that was set back: the start alone
    assert said(noon, "2027-01-04T16:00:00Z") == "11:59:58 AM 2027-01-04 16:59:58 UTC"
    assert said("soon <b>", noon) == "soon <b>"  # as the log stores it


def test_claims_are_named_in_runs() -> None:
    def said(*names: str) -> list[str]:
        return [text(x) for x in log_steps._runs(names)]

    assert said("C01", "C02", "C03", "C05", "C06") == ["C01 to C03", "C05", "C06"]
    assert said("¶7.1", "¶7.2", "¶7.3", "¶8.1") == ["¶7.1 to ¶7.3", "¶8.1"]
    assert said("first", "second") == ["first", "second"] and said() == []
    assert said("C03", "C02", "C01") == ["C03", "C02", "C01"]  # in the order given
    many = said(*(f"C{n}" for n in range(0, 100, 2)))
    assert len(many) == log_steps.NAMED + 1 and many[-1] == "30 more"


def test_steps_hold_every_entry_once_in_the_logs_own_order(conn) -> None:
    log, known = log_steps.entries(conn), log_steps.jobs(conn)
    for apart in (False, True):
        made = log_steps.steps(log, known, apart)
        assert sorted(x.seq for s in made for x in s.entries) == [x.seq for x in log]
        assert all(s.entries == sorted(s.entries) for s in made)
        assert [s.last for s in made] == sorted((s.last for s in made), reverse=True)

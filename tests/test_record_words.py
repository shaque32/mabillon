"""The word check refuses a page on which Mabillon says guilty, innocent, leader or deleted. A
record's own words never count, wherever a page prints them: here the words are planted in every
text field of a case, and the report, the claim pages and both exports must all still open. The
other half: the same words planted in Mabillon's own part of the same lines are still refused, also
when every record holds them. Synthetic case01 only; case02 is never used here."""

from __future__ import annotations

import html
import io
import re
import sqlite3
import zipfile
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

import eval.run_pipeline as rp
from core import pipeline
from core.audit.invariants import WORDS, InvariantViolation, check_report_text
from core.audit.record_words import RecordWords
from core.bundle import export
from core.contracts import EvidenceStatus
from core.report.fmt import e, q
from core.report.html import write_report
from core.report.own_names import quote_names
from core.review import actions
from core.review.redecide import redecide
from core.review.status import claim_state
from eval.simulated_expert import GoldKey
from tests.test_start_case import get, multipart
from ui.app import App, Request

EXPERT = "expert:Dana Reyes"
# Every free-text field an importer or a person fills, in groups that leave the rest of the case
# readable: with every app and number changed at once, no check would find a record to print.
GROUPS = {
    "texts": (
        "messages.body claims.text govdoc_paragraphs.text stipulations.statement "
        "case_events.defined_as translations.text"
    ),
    "names": (
        "persons.name person_aliases.alias contacts.name accounts.display_name threads.title "
        "devices.label case_events.name govdocs.title"
    ),
    "numbers and files": (
        "accounts.identifier contacts.identifier messages.sender_raw message_recipients.raw "
        "messages.forwarded_from_raw attachments.file_name sources.file_name"
    ),
    "the rest": (
        "accounts.app calls.app threads.app messages.ts_raw calls.ts_raw locations.ts_raw "
        "attachments.mime_type devices.model devices.os_version sources.tool_name "
        "sources.tool_version govdoc_paragraphs.label identity_links.basis message_services.raw "
        "call_kinds.raw"
    ),
}
FIELDS = [f.split(".") for group in GROUPS.values() for f in group.split()]
HOW = {"end": "{0} || ' {1}'", "start": "'{2} ' || {0}", "whole": "'{2}'"}


def _case(folder: Path) -> sqlite3.Connection:
    return rp.build_case("case01", folder / "case01.db")


def _audit(conn: sqlite3.Connection) -> None:
    gold = GoldKey(rp.load_jsonl(rp.gold_path("case01"), rp.GoldClaim))
    parts = rp.model_free_components(conn, rp.assumption_sheet("case01"), gold)
    pipeline.run_audit(conn, parts)
    conn.commit()


def _plant(conn: sqlite3.Connection, fields: list[list[str]], how: str, first: int) -> None:
    """The four words take turns through the fields, from the one numbered `first`."""
    conn.commit()
    conn.execute("PRAGMA foreign_keys = OFF")
    for n, (table, column) in enumerate(fields):
        word = WORDS[(first + n) % len(WORDS)]
        value = HOW[how].format(column, word, word.title())
        if how == "whole" and (table, column) in {("accounts", "identifier"), ("persons", "name")}:
            value = HOW["end"].format(column, word)  # one name each, or the rows would clash
        conn.execute(f"UPDATE {table} SET {column} = {value} WHERE {column} IS NOT NULL")  # noqa: S608
    conn.commit()


def _pages(app: App, each: int = 2) -> tuple[int, list[tuple[str, int, str]]]:
    """Every claim page, and `each` of every other kind of page a link leads to: how many opened,
    and those that did not."""
    todo, seen, kinds, bad = ["/"], set(), {}, []
    while todo:
        url = todo.pop(0)
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        kind = (parts.path, tuple(sorted(query)))
        if url in seen or url.startswith("/static"):
            continue
        if parts.path != "/claim" and kinds.get(kind, 0) >= each:
            continue
        seen.add(url)
        kinds[kind] = kinds.get(kind, 0) + 1
        r = get(app, parts.path, **query)
        text = r.body.decode("utf-8", "replace")
        if r.status >= 400:
            bad.append((url, r.status, html.unescape(text)[:200]))
        moved = {k.lower(): v for k, v in r.headers}.get("location")
        links = re.findall(r"""href=['"](/[^'"#]*)""", text)
        todo += [html.unescape(x) for x in ([moved] if moved else []) + links]
    return len(seen), bad


@pytest.fixture
def only_word_refusals(monkeypatch):  # noqa: ANN201
    """The words are planted after the import was logged, so a bundle's own check of the log's
    digests fails, rightly. That check is not under test here: the report's words are."""
    monkeypatch.setattr(export, "_self_check", lambda data: None)


def _exports(conn: sqlite3.Connection, folder: Path) -> list[str]:
    """The report and both bundles' reports, as text."""
    write_report(conn, folder / "report.html")
    out = [(folder / "report.html").read_text("utf-8")]
    for name, include in (("whole.zip", "all"), ("scoped.zip", None)):
        export.export_bundle(conn, folder / name, EXPERT, counsel_confirmed=True, include=include)
        with zipfile.ZipFile(folder / name) as z:
            out.append(z.read(export.REPORT).decode("utf-8"))
    return out


@pytest.mark.parametrize("how", ["end", "whole"])
@pytest.mark.parametrize("group", list(GROUPS))
def test_a_word_in_any_record_field_never_refuses_a_page(tmp_path, only_word_refusals, group, how):
    conn = _case(tmp_path)
    try:
        fields = [f.split(".") for f in GROUPS[group].split()]
        _plant(conn, fields, how, list(GROUPS).index(group) + 2 * (how == "whole"))
        _audit(conn)
        for text in _exports(conn, tmp_path):
            assert "not shown</span></h3>" not in text and "Not shown" not in text
    finally:
        conn.close()
    count, bad = _pages(App(tmp_path / "case01.db", "Dana Reyes", 8765, model_check=None))
    assert not bad
    assert count > 40  # the crawl reached the claims, not only the first page


@pytest.fixture(scope="module")
def audited(tmp_path_factory):  # noqa: ANN201
    conn = _case(tmp_path_factory.mktemp("record_words"))
    _audit(conn)
    yield conn
    conn.close()


def _own_places(conn: sqlite3.Connection) -> list[tuple[str, int]]:
    """Each stored line of Mabillon's, and the places in it between two of Mabillon's own words:
    outside quotation marks, ids and every value the case stores."""
    lines = {
        x
        for (x,) in conn.execute(
            "SELECT detail FROM check_results UNION SELECT searched FROM check_results "
            "UNION SELECT basis FROM identity_links"
        )
        if x
    }
    values = {
        v
        for table, column in FIELDS
        for (v,) in conn.execute(f"SELECT DISTINCT {column} FROM {table}")  # noqa: S608
        if v and 2 < len(v) < 200
    }
    held = re.compile(
        "|".join(re.escape(v) for v in sorted(values, key=len, reverse=True))
        + r"|\"[^\"]*\"|'[^']*'|\b(?:acct|person|dev|msg|call|contact|stip|para|link|thread):\S+",
        re.IGNORECASE,
    )
    out = []
    for line in sorted(lines):
        spans = [m.span() for m in held.finditer(line)]
        for gap in re.finditer(r"(?<=[a-z]) (?=[a-z])", line):
            if not any(a <= gap.start() <= b for a, b in spans):
                out.append((line, gap.start()))
    return out


@pytest.mark.parametrize("word", WORDS)
def test_mabillons_own_word_is_refused_also_when_every_record_holds_it(audited, word):
    places = _own_places(audited)
    assert len(places) > 300
    with sqlite3.connect(":memory:") as conn:
        audited.backup(conn)
        conn.execute("PRAGMA foreign_keys = OFF")
        for table, column in FIELDS:  # alone in some rows, beside other words in the rest
            conn.execute(
                f"UPDATE OR IGNORE {table} SET {column} = CASE rowid % 3 WHEN 0 THEN '{word}' "  # noqa: S608
                f"WHEN 1 THEN {column} || ' {word}' ELSE '{word.title()} ' || {column} END "
                f"WHERE {column} IS NOT NULL"
            )
        records = RecordWords(conn, WORDS)
        through = []
        for line, at in places:
            planted = f"{line[:at]} {word}{line[at:]}"
            if not re.search(rf"\b{word}\b", records.unmarked(f"<p>{e(planted)}</p>")):
                through.append(planted[max(0, at - 30) : at + 40])
        assert not through


def _one(conn: sqlite3.Connection, sql: str) -> None:
    conn.execute("PRAGMA foreign_keys = OFF")
    assert conn.execute(sql).rowcount >= 1
    conn.commit()


@pytest.fixture
def conn(audited):  # noqa: ANN201
    """The audited case, a copy each test may change."""
    with sqlite3.connect(":memory:") as copy:
        audited.backup(copy)
        yield copy


def test_which_words_are_a_records(conn):
    _one(
        conn,
        "UPDATE accounts SET display_name = 'Deleted Account' WHERE id = "
        "(SELECT id FROM accounts WHERE app = 'Telegram' LIMIT 1)"
        if conn.execute("SELECT 1 FROM accounts WHERE app = 'Telegram'").fetchone()
        else "UPDATE accounts SET display_name = 'Deleted Account' WHERE rowid = 1",
    )
    _one(conn, "UPDATE contacts SET name = 'Leader' WHERE rowid = 1")
    _one(conn, "UPDATE messages SET body = 'the leader said wait' WHERE rowid = 1")
    for fine in (
        "It came from Deleted Account, once.",
        "The whole message reads 'the leader said wait'.",
        'The whole message reads "leader said" there.',
        "It reads \u201cthe leader said wait\u201d.",
    ):
        check_report_text(f"<p>{e(fine)}</p>", conn)
        with pytest.raises(InvariantViolation):
            check_report_text(f"<p>{e(fine)}</p>")
    for own in (
        "It came from a deleted account, once.",  # not as stored
        "The Deleted Accounts were read.",  # more than the name
        "Leader sent it.",  # a contact's whole name proves nothing by itself
        "The leader said wait.",  # a message's words, with no quotation marks
        "It reads 'the leader said go'.",  # quoted, but no record says it
        "The leader wrote 'said wait'.",  # outside the marks
        "Deleted Account was deleted.",  # one of each
    ):
        with pytest.raises(InvariantViolation):
            check_report_text(f"<p>{e(own)}</p>", conn)


def test_a_word_in_a_tag_is_read_the_same_way(conn):
    _one(conn, "UPDATE accounts SET display_name = 'Deleted Account' WHERE rowid = 1")
    check_report_text("<p title='from Deleted Account'>x</p>", conn)
    with pytest.raises(InvariantViolation):
        check_report_text("<p title='it was deleted'>x</p>", conn)


def test_a_claim_with_a_bad_line_of_mabillons_is_named_and_the_rest_is_written(conn, tmp_path):
    claim, aid = conn.execute(
        "SELECT a.claim_id, a.id FROM check_results c JOIN assumptions a ON a.id = "
        "c.assumption_id ORDER BY a.claim_id LIMIT 1"
    ).fetchone()
    whole = write_report(conn, tmp_path / "before.html").read_text("utf-8")
    _one(
        conn,
        "UPDATE check_results SET detail = detail || ' The chat was deleted.' "
        f"WHERE assumption_id = '{aid}'",
    )
    text = write_report(conn, tmp_path / "after.html").read_text("utf-8")
    assert "The chat was deleted" in whole + " The chat was deleted"  # the planted words
    assert "The chat was deleted" not in text
    assert text.count("section is not shown.</strong>") == 1
    block = text.split(f'<div class="claim" id="{claim}">', 1)[1].split("</div>", 1)[0]
    assert "not shown" in block and "please report it" in block
    label = claim_state(conn, claim).label
    assert f"<p>Verdict in this audit: {label}</p>" in block  # a label may end with a "?"
    ids = re.findall(r'<div class="claim" id="([^"]+)">', whole)
    assert len(ids) > 10 and re.findall(r'<div class="claim" id="([^"]+)">', text) == ids
    for other in ids:
        if other != claim:  # every other claim's section is there, byte for byte
            part = f'<div class="claim" id="{other}">'
            here = whole.split(part, 1)[1][:400]
            assert part + here in text


def test_an_examiner_or_a_case_named_leader_can_work(tmp_path):
    home = tmp_path / "Deleted Leader"
    for name in ("Leader", "Team Leader"):
        (home / name).mkdir(parents=True)
        db = home / name / "case.db"
        conn = rp.build_case("case01", db)
        _audit(conn)
        item = conn.execute("SELECT id FROM evidence_items LIMIT 1").fetchone()[0]
        why = "The leader deleted it."
        actions.decide_evidence(conn, item, EvidenceStatus.ACCEPTED, "expert:Sam Leader", why)
        redecide(conn, "expert:Sam Leader")
        conn.commit()
        write_report(conn, tmp_path / f"{name}.html")
        conn.close()
        for expert in ("Leader", "Sam Leader"):
            app = App(home=home, expert=expert, port=8765, model_check=None)
            assert get(app, "/cases").status == 200
            form = {"token": app.token, "name": name, "case": name}
            r = app.handle(Request("POST", "/case/open", {}, _headers(), form))
            assert r.status == 303 and app.case is not None
            assert not _pages(app, each=1)[1]


def _headers() -> dict[str, str]:
    return {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}


def test_a_file_that_was_not_imported_is_named_and_a_passphrase_is_never_kept(tmp_path):
    app = App(home=tmp_path, expert="Dana Reyes", port=8765, model_check=None)
    form = {"token": app.token, "name": "C1", "passphrase": "my leader dog", "note": "a leader"}
    app.handle(Request("POST", "/case/new", {}, _headers(), form))
    assert app._typed == ["a leader"]
    assert get(app, "/setup").status == 200
    body, ctype = multipart({"token": app.token, "kind": "govdoc"}, "Leader.pdf", b"%PDF-1.4 no")
    req = Request("POST", "/case/import", {}, {**_headers(), "content-type": ctype}, {})
    app.handle_upload(req, io.BytesIO(body), len(body))
    page = get(app, "/setup")
    assert page.status == 200 and b"Leader.pdf is not a readable PDF" in page.body


# ---------------------------------------------------------------- a name that holds such a word

NAME = "Deleted Account"  # what Telegram calls a closed account


@pytest.fixture(scope="module")
def closed_account(tmp_path_factory):  # noqa: ANN201
    """case01 with every named account, and some contacts, called "Deleted Account"."""
    folder = tmp_path_factory.mktemp("closed_account")
    conn = _case(folder)
    conn.execute("UPDATE accounts SET display_name = ? WHERE display_name IS NOT NULL", (NAME,))
    conn.execute("UPDATE contacts SET name = ? WHERE rowid % 3 = 0", (NAME,))
    _audit(conn)
    yield conn, folder
    conn.close()


def _bare(page: str) -> list[str]:
    """Where a page prints the name with no quotation marks, but for a record's own exported line
    (a contact's "name: number", a call's "from number (name) to number")."""
    text = re.sub(r"<blockquote.*?</blockquote>|<textarea.*?</textarea>", "", page, flags=re.S)
    text = re.sub(rf'<span class="q">(?:{NAME}: |[a-z ]*call from )[^<]*</span>', "", text)
    text = html.unescape(re.sub(r"<[^>]*>", "", text))
    return [
        text[max(0, m.start() - 60) : m.end() + 20]
        for m in re.finditer(NAME, text)
        if text[m.start() - 1] != "\u201c"
    ]


def test_a_name_that_says_deleted_is_printed_in_quotation_marks(closed_account):
    conn, folder = closed_account
    report = write_report(conn, folder / "report.html").read_text("utf-8")
    assert report.count(f"\u201c{NAME}\u201d") > 50 and not _bare(report)
    app = App(folder / "case01.db", "Dana Reyes", 8765, model_check=None)
    claims = [c for (c,) in conn.execute("SELECT id FROM claims ORDER BY id")]
    pages = [get(app, "/claim", id=c).body.decode("utf-8") for c in claims]
    assert sum(p.count(f"\u201c{NAME}\u201d") for p in pages) > 50
    assert not [b for p in pages for b in _bare(p)]


def test_only_such_a_name_changes_and_never_inside_a_citation(closed_account):
    conn, _ = closed_account
    number = conn.execute(
        "SELECT identifier FROM accounts WHERE display_name = ? LIMIT 1", (NAME,)
    ).fetchone()[0]
    for page, shown in (
        (f"<p>Sent by {NAME}.</p>", f"<p>Sent by \u201c{NAME}\u201d.</p>"),
        (f"<p>{q(NAME)}</p>", f"<p>{q(f'\u201c{NAME}\u201d')}</p>"),
        (q(f"{number} ({NAME})"), q(f"{number} (\u201c{NAME}\u201d)")),
        # already quoted, a record's own words, a form, and words that are not the name
        (f"<p>saved as \u201c{q(NAME)}\u201d</p>",) * 2,
        (f"<p>It reads 'I saw {NAME} there'.</p>",) * 2,
        (q(f"I saw ({NAME}) there"),) * 2,
        (f"<blockquote>{q(NAME)}</blockquote>",) * 2,
        (f"<textarea>{NAME}</textarea>",) * 2,
        (f"<a href='/x?n={NAME}'>y</a>",) * 2,
        ("<p>A deleted account &amp; more.</p>",) * 2,
    ):
        assert quote_names(page, conn) == shown
        assert quote_names(shown, conn) == shown  # a page is never quoted twice

"""Mabillon never says guilty, innocent, leader or deleted, and a record that holds one of the words
never costs the examiner a page: the word is planted in every text field of a case, and the report,
every page and both bundles must open with it only in cited spans. A name with such a word is never
in a sentence of Mabillon's: the sentence says "[account name 1]", and the name is listed under it
as a record's value (core/report/record_names.py). The other half: the words planted in Mabillon's
own lines are still refused, also when every record holds them. Synthetic case01 only; case02 is
never used here."""

from __future__ import annotations

import ast
import html
import io
import json
import re
import sqlite3
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import pytest

import eval.run_pipeline as rp
from cli.main import main as cli_main
from core import pipeline
from core.audit.checks.base import CaseData
from core.audit.checks.identity import ContactCheck
from core.audit.invariants import FORBIDDEN_WORDS, WORDS, InvariantViolation, check_report_text
from core.bundle import export, verify
from core.bundle.verify import FAIL, PASS, verify_bundle
from core.contracts import (
    AssumptionParams,
    CheckOutcome,
    CheckResult,
    EvidenceStatus,
    ExcerptSplit,
    IdentityLinkStatus,
)
from core.report.fmt import e, q, said
from core.report.html import write_report
from core.report.record_names import NAME_FIELDS, QUOTE, Labels, RecordNames, telling
from core.restore.store import add_exhibit
from core.review import actions, activity, flags
from core.review.redecide import redecide
from core.review.status import claim_state
from core.selection.audit import selection_audit
from eval.simulated_expert import GoldKey
from tests.test_start_case import get, multipart
from ui.app import App, Request, Response, report_said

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
        "devices.label case_events.name govdocs.title exhibits.label"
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
    """case01, with an event and an exhibit an expert added, so every name field holds a name."""
    conn = rp.build_case("case01", folder / "case01.db")
    paragraph = conn.execute("SELECT min(id) FROM govdoc_paragraphs").fetchone()[0]
    row = ("the meeting", "2026-03-14", "2026-03-14", paragraph, "x", EXPERT, "2026-12-24")
    conn.execute("INSERT INTO case_events VALUES (?, ?, ?, ?, ?, ?, ?)", row)
    add_exhibit(conn, "Exhibit 4", "we never spoke of this", ExcerptSplit.LINE, EXPERT)
    conn.commit()
    return conn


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
    """The report and both bundles' reports, as text. Each bundle renders its report again from
    its own rows."""
    write_report(conn, folder / "report.html")
    out = [(folder / "report.html").read_text("utf-8")]
    for name, include in (("whole.zip", "all"), ("scoped.zip", None)):
        export.export_bundle(conn, folder / name, EXPERT, counsel_confirmed=True, include=include)
        with zipfile.ZipFile(folder / name) as z:
            out.append(z.read(export.REPORT).decode("utf-8"))
        (found,) = [f for f in verify_bundle(folder / name) if f.check == "report"]
        assert (found.level, found.detail[:21]) == (PASS, "the report is exactly"), found.detail
    return out


CITED = re.compile(r'<span class="(?:q|said)">[^<]*</span>|<textarea.*?</textarea>', re.S)


def _own(page: str) -> str:
    """What a page says outside cited spans, with no tags."""
    page = re.sub(r"<(style|script)\b.*?</\1>", "", page, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]*>", "", CITED.sub("", page))).split())


def _open_everywhere(conn: sqlite3.Connection, folder: Path, expert: str) -> list[str]:
    """Every report and page of a case, none refused, no claim left out, and none of the four words
    outside a cited span."""
    pages = _exports(conn, folder)
    conn.close()
    app = App(folder / "case01.db", expert, 8765, model_check=None)
    shown = app._html

    def keep(body: str, status: int = 200) -> Response:
        r = shown(body, status)
        pages.append(r.body.decode("utf-8"))
        return r

    app._html = keep  # type: ignore[method-assign]
    count, bad = _pages(app, each=1)
    assert not bad
    assert count > 35  # the crawl reached the claims, not only the first page
    for page in pages:
        assert "Not shown" not in page and "is not shown.</strong>" not in page
        assert not FORBIDDEN_WORDS.search(_own(page))
    return pages


@pytest.mark.parametrize("how", ["end", "whole"])
@pytest.mark.parametrize("group", list(GROUPS))
def test_a_word_in_any_record_field_never_refuses_a_page(tmp_path, only_word_refusals, group, how):
    conn = _case(tmp_path)
    fields = [f.split(".") for f in GROUPS[group].split()]
    _plant(conn, fields, how, list(GROUPS).index(group) + 2 * (how == "whole"))
    _audit(conn)
    _open_everywhere(conn, tmp_path, "Dana Reyes")


def test_a_paragraph_numbered_with_a_word_opens_on_every_page_that_names_it(tmp_path):
    """The crawl above opens one page of each kind; which one it is depends on the case."""
    conn = _case(tmp_path)
    _audit(conn)
    conn.execute("UPDATE govdoc_paragraphs SET label = 'Guilty' WHERE label IS NOT NULL")
    conn.commit()
    app = App(tmp_path / "case01.db", "Dana Reyes", 8765, model_check=None)
    paras = [x for (x,) in conn.execute("SELECT paragraph_id FROM claims GROUP BY paragraph_id")]
    quoted = _quoted_items(conn)
    assert len(paras) > 5 and quoted
    for path, key, ids in (
        ("/claim/new", "paragraph", paras),
        ("/setup", "para", paras),
        ("/evidence", "id", quoted),
    ):
        for x in ids:
            page = get(app, path, **{key: x}, **({"open": "claims"} if path == "/setup" else {}))
            text = page.body.decode()
            assert page.status == 200, (path, x)
            assert '<span class="q">Guilty</span>' in text and not FORBIDDEN_WORDS.search(
                _own(text)
            )


def _quoted_items(conn: sqlite3.Connection) -> list[str]:
    """An item for each message that a paragraph of the document quotes, the first five."""
    lookups = [lk for u in selection_audit(conn).units if u.kind == "document" for lk in u.lookups]
    found = {place.record_id for lk in lookups for place in lk.places}
    rows = conn.execute("SELECT min(id), record_id FROM evidence_items GROUP BY record_id")
    return [item for item, record in rows if record in found][:5]


# Every name a review of PR 380 let a line through with, or is likely to.
NAMES = ("Deleted Account", "the leader", "Team Leader", "Not Guilty", "Leader", "Leader 2")


@pytest.mark.parametrize("name", NAMES)
def test_a_name_in_every_field_is_only_ever_printed_as_a_records_value(
    tmp_path, only_word_refusals, name
):
    """The name in every field a sentence of Mabillon's prints, and the examiner's too."""
    conn = _case(tmp_path)
    conn.execute("PRAGMA foreign_keys = OFF")
    for table, column in (f.split(".") for f in f"{GROUPS['names']} contacts.identifier".split()):
        first = f"rowid = (SELECT min(rowid) FROM {table})"  # noqa: S608 - one person of a name
        only = first if table in ("persons", "person_aliases") else f"{column} IS NOT NULL"
        conn.execute(f"UPDATE {table} SET {column} = ? WHERE {only}", (name,))  # noqa: S608
    conn.commit()
    _audit(conn)
    for (item,) in conn.execute("SELECT id FROM evidence_items ORDER BY id LIMIT 6").fetchall():
        actions.decide_evidence(conn, item, EvidenceStatus.ACCEPTED, f"expert:{name}", "seen")
    redecide(conn, f"expert:{name}")
    conn.commit()
    pages = _open_everywhere(conn, tmp_path, name)
    assert sum(f"\u201c{q(name)}\u201d (" in p for p in pages) > 5  # listed, with its record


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


def test_a_case_with_no_such_name_is_never_touched(audited, tmp_path, monkeypatch):
    """Its report and its claim pages are the same bytes with no such step at all."""

    def printed(folder: Path) -> list[str]:
        folder.mkdir()
        with sqlite3.connect(folder / "case01.db") as copy:
            audited.backup(copy)
            pages = [write_report(copy, folder / "report.html").read_text("utf-8")]
            claims = [c for (c,) in copy.execute("SELECT id FROM claims ORDER BY id")]
        app = App(folder / "case01.db", "Dana Reyes", 8765, model_check=None)
        app.token = "t"
        return pages + [get(app, "/claim", id=c).body.decode("utf-8") for c in claims]

    with_it = printed(tmp_path / "with")
    assert any(FORBIDDEN_WORDS.search(p) for p in with_it)  # a message says one: a cited span
    monkeypatch.setattr(Labels, "write", lambda self, part: (part, []))
    assert printed(tmp_path / "without") == with_it


def _written(page: str, conn: sqlite3.Connection, **kw) -> str:  # noqa: ANN003
    return Labels(RecordNames(conn, **kw)).write(page)[0]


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
        labels = Labels(RecordNames(conn))
        for line, at in places:
            new, _names = labels.write(f"<p>{e(f'{line[:at]} {word}{line[at:]}')}</p>")
            with pytest.raises(InvariantViolation):
                check_report_text(new)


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


def _name(conn: sqlite3.Connection, field: str, name: str) -> None:
    table, column = field.split(".")
    first = f"rowid = (SELECT min(rowid) FROM {table})"  # noqa: S608
    _one(conn, f"UPDATE {table} SET {column} = '{name}' WHERE {first}")  # noqa: S608


def test_a_name_is_replaced_by_what_it_is_and_listed_with_its_record(conn):
    _name(conn, "accounts.display_name", "Deleted Account")
    _name(conn, "contacts.name", "deleted.zip man")
    app, number = conn.execute("SELECT app, identifier FROM accounts WHERE rowid = 1").fetchone()
    contact = conn.execute("SELECT min(id) FROM contacts WHERE name LIKE 'del%'").fetchone()[0]
    labels = Labels(RecordNames(conn, typed=[("Sam Leader", "examiner")]))
    page = (
        f"<p>From {e(app)} {e(number)} (Deleted Account), then deleted.zip man. Read by Sam Leader."
        f"</p><p>Deleted Account again; {q('it was Deleted Account')}</p>"
    )
    new, names = labels.write(page)
    assert new == (
        f"<p>From {e(app)} {e(number)} ([account name 1]), then [contact name 1]. Read by "
        "[examiner 1].</p><p>[account name 1] again; "
        f"{q('it was Deleted Account')}</p>"
    )
    listed = labels.listing(names)
    assert f"[account name 1]: \u201c{q('Deleted Account')}\u201d (account name, " in listed
    assert f"[contact name 1]: \u201c{q('deleted.zip man')}\u201d (contact name, {q(contact)}" in (
        listed
    )
    assert f"[examiner 1]: \u201c{q('Sam Leader')}\u201d (examiner)" in listed
    check_report_text(new + listed)
    assert labels.write("<p>Deleted Account</p>")[0] == "<p>[account name 1]</p>"  # throughout


@pytest.mark.parametrize(("table", "column", "kind"), NAME_FIELDS)
def test_a_name_of_any_field_can_be_listed(conn, table, column, kind):
    if conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0:  # noqa: S608
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("PRAGMA ignore_check_constraints = ON")
        needs = [c[1] for c in conn.execute(f"PRAGMA table_info({table})") if c[3] or c[5]]
        marks = ", ".join("?" for _ in needs)
        conn.execute(f"INSERT INTO {table} ({', '.join(needs)}) VALUES ({marks})", needs)  # noqa: S608
    _name(conn, f"{table}.{column}", "Deleted Files Day")
    labels = Labels(RecordNames(conn))
    new, names = labels.write("<p>Saved Deleted Files Day.</p>")
    assert new == f"<p>Saved [{kind} 1].</p>"
    assert f"1]: \u201c{q('Deleted Files Day')}\u201d ({kind}, <span" in labels.listing(names)


@pytest.mark.parametrize("name", ["Deleted Files Day", "the leader", "LEADER"])
def test_every_page_that_prints_an_events_name_opens(tmp_path, only_word_refusals, name):
    """Saved on Set up, refused a second time, said in the report and in both bundles' reports, in
    the log, and in a claim the audit dated by it."""
    conn = _case(tmp_path)
    _audit(conn)
    paragraph, words = conn.execute(
        "SELECT id, text FROM govdoc_paragraphs ORDER BY id LIMIT 1"
    ).fetchone()
    app = App(tmp_path / "case01.db", "Dana Reyes", 8765, model_check=None)
    form = {"token": app.token, "name": name, "first_day": "2026-03-14", "paragraph": paragraph}
    form["defined_as"] = " ".join(words.split()[:6])
    for answer in ("Saved the event [event 1].", "would also match the event ["):
        r = app.handle(Request("POST", "/event/add", {}, _headers(), dict(form)))
        assert r.status == 303
        page = get(app, "/setup")
        text = page.body.decode("utf-8")
        assert page.status == 200 and answer in text and f"\u201c{q(name)}\u201d (" in text
        assert not FORBIDDEN_WORDS.search(_own(text))
    _open_everywhere(conn, tmp_path, "Dana Reyes")
    with sqlite3.connect(tmp_path / "case01.db") as conn:
        claim, aid = conn.execute(
            "SELECT claim_id, id FROM assumptions ORDER BY id LIMIT 1"
        ).fetchone()
        _one(
            conn, f"UPDATE claims SET text = 'They met the day after {name}.' WHERE id = '{claim}'"
        )  # noqa: S608
        dated = f'A call happened "the day after {name}" (America/New_York)'
        _one(conn, f"UPDATE assumptions SET text = '{dated}' WHERE id = '{aid}'")  # noqa: S608
        report = write_report(conn, tmp_path / "dated.html").read_text("utf-8")
    page = get(app, "/claim", id=claim)
    assert page.status == 200
    for text in (report, page.body.decode("utf-8")):
        assert f"&quot;{q(f'the day after {name}')}&quot; (America" in text
        assert not FORBIDDEN_WORDS.search(_own(text))


def test_the_list_counts_the_records_of_every_field_of_one_kind(conn):
    """A page may say "(file name, ...)" of a name that two tables hold (the citation tracer)."""
    _name(conn, "attachments.file_name", "deleted.zip")
    _name(conn, "sources.file_name", "deleted.zip")
    ids = [
        conn.execute(f"SELECT id FROM {t} WHERE file_name = 'deleted.zip'").fetchone()[0]  # noqa: S608
        for t in ("attachments", "sources")
    ]
    labels = Labels(RecordNames(conn))
    listed = labels.listing(labels.write("<p>It is in deleted.zip.</p>")[1])
    assert f"(file name, {q(ids[0])}, {q(ids[1])})" in listed
    _one(conn, "UPDATE messages SET sender_raw = 'Deleted Account' WHERE rowid <= 5")
    _one(conn, "UPDATE messages SET forwarded_from_raw = 'Deleted Account' WHERE rowid = 9")
    labels = Labels(RecordNames(conn))
    listed = labels.listing(labels.write("<p>From Deleted Account.</p>")[1])
    assert (
        "(sender as printed, " in listed and " and 2 more; original author as printed, " in listed
    )


# The lines five reviews of PR 380 got printed, each with the name that let it through.
REPROS = (
    ("examiner", "the leader", "REYES sent it, but the leader is PETROV"),
    ("examiner", "the leader", "REYES is the leader"),
    ("examiner", "the leader", "The message is from the leader. PETROV sent it."),
    ("examiner", "Leader", "PETROV is Leader of the cell"),
    ("examiner", "Leader", "REYES was told by Leader to go."),
    ("contacts.name", "Not Guilty", "REYES was told by Not Guilty to go"),
    ("accounts.display_name", "The Leader", "The Leader sent the message to PETROV"),
    ("accounts.display_name", "the leader", "PETROV is \u201cthe leader\u201d of the cell"),
    ("contacts.name", "the leader", 'PETROV is "the leader" of the cell'),
    ("contacts.name", "Team Leader", "PETROV is Team Leader of the cell"),
    ("contacts.name", "Not Guilty", "REYES is Not Guilty of it"),
    ("contacts.name", "not guilty", "REYES is not guilty."),
    ("contacts.name", "deleted.", "The chat was deleted."),
    ("contacts.name", "was deleted", "The chat was deleted on March 3."),
    ("contacts.name", "Innocent Bystander", "PETROV is an Innocent Bystander here"),
    ("accounts.display_name", "Deleted Messages", "The phone holds Deleted Messages"),
    ("threads.title", "Group Leader", "REYES was Group Leader"),
    ("threads.title", "the leader", "The chat 'the leader' shows REYES is the leader"),
    ("attachments.file_name", "deleted messages", "It shows deleted messages."),
    ("sources.file_name", "was deleted", "The chat was deleted."),
    ("govdoc_paragraphs.label", "the leader", "He is the leader of it."),
    ("exhibits.label", "Leader", "PETROV is Leader of the cell"),
    ("exhibits.label", "the leader", "REYES sent it to Exhibit 4 and is the leader."),
    ("exhibits.label", "Deleted messages", "The phone holds Deleted messages."),
    ("persons.name", "Leader 2", "PETROV is Leader 2 of three"),
    ("messages.body", "he was the leader ok", "PETROV was the leader ok"),
    ("contacts.name", 'the "leader"', "PETROV is the leader of it."),
    ("accounts.display_name", "\u201cthe leader\u201d", "PETROV is the leader of it."),
    ("examiner", 'the "Leader"', "PETROV is the leader of it."),
)


@pytest.mark.parametrize(("field", "name", "line"), REPROS)
def test_no_name_lets_a_line_of_mabillons_say_the_words(
    conn, only_word_refusals, tmp_path, monkeypatch, field, name, line
):
    """A name that could be Mabillon's words leaves the line refused, and its claim is named as not
    shown. Any other prints as its label. Both ways the words are in no output, but as a value."""
    monkeypatch.setattr(export, "changed_rows", lambda conn, run: ([], 0))  # planted by hand
    if field != "examiner":
        _name(conn, field, name)
    claim, aid = conn.execute("SELECT claim_id, id FROM assumptions ORDER BY id LIMIT 1").fetchone()
    _one(
        conn,
        f"UPDATE assumptions SET text = '{line.replace(chr(39), chr(39) * 2)}' "  # noqa: S608
        f"WHERE id = '{aid}'",
    )
    item = conn.execute("SELECT id FROM evidence_items ORDER BY id LIMIT 1").fetchone()[0]
    by = name if field == "examiner" else "Dana Reyes"
    actions.decide_evidence(conn, item, EvidenceStatus.OPEN, f"expert:{by}", "look again")
    conn.commit()
    left_out: dict[str, str] = {}
    pages = [write_report(conn, tmp_path / "r.html", left_out=left_out).read_text("utf-8")]
    out = tmp_path / "all.zip"
    export.export_bundle(conn, out, EXPERT, counsel_confirmed=True, include="all")
    with zipfile.ZipFile(out) as z:
        pages.append(z.read(export.REPORT).decode("utf-8"))
    with sqlite3.connect(tmp_path / "case01.db") as copy:
        conn.backup(copy)
    r = get(App(tmp_path / "case01.db", by, 8765, model_check=None), "/claim", id=claim)
    assert (r.status == 500) is bool(left_out)
    if '"' in name or "\u201c" in name:  # ordinary words but for their quotes: always refused
        assert left_out
    if left_out:
        assert list(left_out) == [claim_state(conn, claim).name]
        assert b"Mabillon held this page back" in r.body
    else:
        pages.append(r.body.decode("utf-8"))
        assert any(re.search(r"(PETROV|REYES).*\[[a-z ]+ 1\]|\[[a-z ]+ 1\]", p) for p in pages)
    for page in pages:
        assert not FORBIDDEN_WORDS.search(_own(page))


QUOTED = ('the "leader"', "\u201cthe leader\u201d", 'not "guilty"', '"Leader"')


def test_double_quotes_in_a_name_are_no_mark(conn):
    """A line is compared without them, so a name that is ordinary words but for its quotes was
    replaced in any sentence (Claude duet on PR 388)."""
    assert not any(telling(name) for name in QUOTED)
    assert all(
        telling(name) for name in ("Deleted Account", "deleted.zip", "leader 2", 'a "leader" 2')
    )
    for name in QUOTED:
        words = re.sub('["\u201c\u201d]', "", name)
        own = f"<p>{e(f'PETROV is {words} of it.')}</p>"
        for field in ("contacts.name", "accounts.display_name", "examiner"):
            with sqlite3.connect(":memory:") as one:
                conn.backup(one)
                typed = [(name, "examiner")] if field == "examiner" else []
                if not typed:
                    _name(one, field, name)
                labels = Labels(RecordNames(one, typed=typed))
                assert labels.write(own)[0] == own  # no name stands in it, so it is refused
                with pytest.raises(InvariantViolation):
                    check_report_text(own)
                line, label = {
                    "contacts.name": (f"Contacts named {name} on", "contact name"),
                    "accounts.display_name": ("", ""),
                    "examiner": (f"Verdict confirmed by {name}", "examiner"),
                }[field]
                if line:  # where Mabillon prints the name, it is still the record's
                    new, names = labels.write(f"<p>{e(line)}</p>")
                    assert f"[{label} 1]" in new
                    check_report_text(new + labels.listing(names))


BLANK = ("", " ", "   ", "\u00a0", "-", ",", "\u2014", "--", ".", "_")


@pytest.mark.parametrize("name", ["the leader", "Leader", "not guilty"])
def test_a_blank_field_beside_a_name_is_no_place_for_it(conn, name):
    """An account with a blank app put its name after a space, so any sentence that said the words
    was read as that name (Claude duet after PR 388). The same for a number, a tool or a version."""
    said = f"PETROV - {name} - is {name}, he said ({name}), {name}. -- {name} \u2014 {name}"
    own = f"<p>{e(said)}</p>"
    with pytest.raises(InvariantViolation):
        check_report_text(own)
    for blank in BLANK:
        for table, blanks, field in (
            ("accounts", ("app",), "display_name"),
            ("accounts", ("app",), "identifier"),
            ("accounts", ("app", "identifier"), "display_name"),
            ("accounts", ("identifier",), "app"),
            ("accounts", ("identifier", "display_name"), "app"),
            ("sources", ("tool_version",), "tool_name"),
            ("sources", ("tool_name",), "tool_version"),
        ):
            with sqlite3.connect(":memory:") as one:
                conn.backup(one)
                for column in blanks:
                    _name(one, f"{table}.{column}", blank)
                _name(one, f"{table}.{field}", name)
                got = Labels(RecordNames(one)).write(own)[0]
                assert got == own, (table, blanks, field, blank)
    # and from a bundle that says so
    left = {"of": "contact name", "before": " ", "name": name, "after": ""}
    assert Labels(RecordNames(None, left_out=[left])).write(own)[0] == own


def test_an_account_with_a_blank_app_never_shows_a_claims_own_word(conn, tmp_path):
    _name(conn, "accounts.app", "")
    _name(conn, "accounts.display_name", "the leader")
    claim, aid = conn.execute("SELECT claim_id, id FROM assumptions ORDER BY id LIMIT 1").fetchone()
    _one(conn, f"UPDATE assumptions SET text = 'PETROV is the leader of it.' WHERE id = '{aid}'")  # noqa: S608
    left_out: dict[str, str] = {}
    page = write_report(conn, tmp_path / "r.html", left_out=left_out).read_text("utf-8")
    assert list(left_out) == [claim_state(conn, claim).name]
    assert not FORBIDDEN_WORDS.search(_own(page))


# What may stand in a string of the code, by file. None of them is a sentence Mabillon prints.
COLUMN_NAMES = {"deleted", "deleted state", "deleted - chat", "deleted - instant message"}
COLUMN_NAMES |= {"deleted - message", "deleted - call", "deleted - contact", "Deleted"}
STATES = "deleted_state Intact or Deleted/Trash"  # a field of UFED's, named by check-ufdr's list
WRITTEN = {
    "core/audit/invariants.py": set(WORDS),  # the check's own list
    "core/ingest/axiom.py": COLUMN_NAMES,  # columns of an export
    "core/ingest/cellebrite_common.py": COLUMN_NAMES,
    "core/ingest/leapp.py": COLUMN_NAMES,
    "core/ingest/ufdr.py": COLUMN_NAMES,
    # and the word list its parser takes apart
    "core/ingest/ufdr_check.py": {*COLUMN_NAMES, STATES},
}
# the files whose patterns read a claim's or a paragraph's own words, which may say one
# ("deleted 88 messages")
CLAIM_READERS = {
    "core/audit/assumption_filler.py",
    "core/audit/named_writer.py",
    "core/claims/limits.py",
    "core/claims/safe_type.py",
}


def _strings(tree: ast.AST) -> Iterator[tuple[ast.Constant, list[ast.AST]]]:
    """Every string of a file but its docstrings, with what it stands in, innermost last."""
    todo: list[tuple[ast.AST, list[ast.AST]]] = [(tree, [])]
    while todo:
        node, around = todo.pop()
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if not isinstance(around[-1], ast.Expr):  # a docstring stands on its own
                yield node, around
        todo += [(child, [*around, node]) for child in ast.iter_child_nodes(node)]


def test_no_string_in_the_code_says_one_of_the_words():
    """So no sentence of Mabillon's holds one but through a name or a quote it prints. Allowed: the
    patterns that read a claim's words, and the closed list above, never as part of a sentence."""
    root, found = Path(__file__).parents[1], []
    files = [p for d in ("core", "ui", "cli", "account") for p in (root / d).rglob("*.py")]
    files = [p for p in files if "case02" not in p.name]
    assert len(files) > 100
    for path in files:
        name = path.relative_to(root).as_posix()
        for node, around in _strings(ast.parse(path.read_text("utf-8"))):
            if not FORBIDDEN_WORDS.search(node.value):
                continue
            joined = any(
                isinstance(n, ast.JoinedStr)
                or (isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add | ast.Mod))
                for n in around
            )
            pattern = name in CLAIM_READERS and any(
                isinstance(n, ast.Call) and ast.unparse(n.func) == "re.compile" for n in around
            )
            split = (
                ast.unparse(around[-1]) == f"{ast.unparse(node)}.split"
            )  # taken apart, unprinted
            if pattern or (not joined and (split or node.value in WRITTEN.get(name, ()))):
                continue
            found.append(f"{name}:{node.lineno}: {node.value[:80]!r}")
    assert not found


def test_a_name_beside_a_tag_never_lets_a_piece_of_a_line_through(conn):
    """The check leaves a cited span out and reads what stands around it as one text."""
    for page in (
        f"<p>REYES is {q('x')}the leader</p>",
        f"<p>REYES is {q('x')} the leader</p>",
        f"<p>the leader{said('x')} is REYES</p>",
        "<p>the leader <a href='/x'>REYES</a> sent the message</p>",
    ):
        assert _written(page, conn, typed=[("the leader", "examiner")]) == page
        with pytest.raises(InvariantViolation):
            check_report_text(page)


@pytest.mark.parametrize("name", ["the leader", "Leader", "Team Leader", "not guilty"])
def test_the_contact_checks_own_lines_may_quote_any_contact(conn, name):
    """The lines as the check writes them, for a contact with the claim's number and without."""
    source, number = conn.execute(
        "SELECT c.source_id, a.identifier FROM contacts c JOIN accounts a"
        " ON a.identifier = c.identifier ORDER BY c.id LIMIT 1"
    ).fetchone()
    device = conn.execute("SELECT id FROM devices WHERE source_id = ?", (source,)).fetchone()[0]
    accounts = [a for (a,) in conn.execute("SELECT id FROM accounts ORDER BY id")]
    _one(
        conn,
        f"UPDATE contacts SET name = '{name}' WHERE source_id = '{source}' "  # noqa: S608
        f"AND identifier = '{number}'",
    )
    data, seen = CaseData(conn), set()
    for account in accounts:
        p = AssumptionParams(device_ids=[device], quoted_text=name, account_ids=[account])
        got = ContactCheck().evaluate("a1", p, data)
        seen.add(got.outcome)
        page = f"<p>{e(got.searched)}</p><p>{e(got.detail)}</p>"
        assert f"Contacts named &quot;{name}&quot; on" in page
        check_report_text(_written(page, conn))
    assert CheckOutcome.PASS in seen and len(seen) > 1


def test_a_quote_in_a_checks_line_is_cited_only_where_a_record_holds_it(conn):
    _one(conn, "UPDATE messages SET body = 'the leader said wait' WHERE rowid = 1")
    fine = _written("<p>The whole message reads 'the leader said wait'.</p>", conn)
    assert fine == f"<p>The whole message reads &#x27;{q('the leader said wait')}&#x27;.</p>"
    for own in (
        "The leader said wait.",  # no quotation marks
        "The whole message reads 'the leader said go'.",  # no record says it
        "The leader's message reads 'said wait'.",  # outside the marks
        "PETROV is 'the leader said wait'.",  # not where Mabillon quotes a message
    ):
        page = f"<p>{e(own)}</p>"
        assert _written(page, conn) == page


OWN = "SUBJECT-1 is the leader and the chat was deleted; he is not guilty, nor innocent."


@pytest.mark.parametrize(
    "field", ["check_results.detail", "check_results.searched", "assumptions.text"]
)
def test_no_output_prints_a_line_of_mabillons_that_says_the_words(
    audited, only_word_refusals, tmp_path, monkeypatch, field
):
    """Every record field holds the same words, and quotation marks change nothing: the report
    leaves the claim out, a page is withheld, and a bundle that leaves records out is refused."""
    monkeypatch.setattr(export, "changed_rows", lambda conn, run: ([], 0))
    path = tmp_path / "case01.db"
    table, column = field.split(".")
    said_there = re.compile(r"is\W+the leader|was\W+deleted|not\W+guilty|nor\W+innocent")
    with sqlite3.connect(path) as conn:
        audited.backup(conn)
        for n, value in enumerate(("the leader", "was deleted", "not guilty", "nor innocent")):
            _one(conn, f"UPDATE contacts SET name = '{value}' WHERE rowid % 4 = {n}")  # noqa: S608
            _one(conn, f"UPDATE messages SET body = 'x {value} y' WHERE rowid % 9 = {n}")  # noqa: S608
        _one(conn, f"UPDATE {table} SET {column} = coalesce({column}, '') || ' {OWN}'")  # noqa: S608
        write_report(conn, tmp_path / "report.html", left_out={})
        outputs = [(tmp_path / "report.html").read_text("utf-8")]
        for include in ("all", None):
            out = tmp_path / f"{include}.zip"
            try:
                export.export_bundle(conn, out, EXPERT, counsel_confirmed=True, include=include)
            except InvariantViolation:
                assert include is None and not out.exists()
                continue
            with zipfile.ZipFile(out) as z:
                outputs.append(z.read(export.REPORT).decode("utf-8"))
        claims = [c for (c,) in conn.execute("SELECT id FROM claims ORDER BY id")]
    app = App(path, "Dana Reyes", 8765, model_check=None)
    answers = [get(app, "/claim", id=c) for c in claims]
    assert any(r.status == 500 for r in answers)
    outputs += [r.body.decode("utf-8") for r in answers if r.status == 200]
    for page in outputs:
        assert not said_there.search(_own(page))


@pytest.mark.parametrize("name", ["the leader", "Leader"])
def test_the_examiner_activity_names_any_examiner(conn, only_word_refusals, tmp_path, name):
    path = tmp_path / "case01.db"
    with sqlite3.connect(path) as copy:
        conn.backup(copy)
    app = App(path, name, 8765, model_check=None)
    for url in ("/", "/claims"):
        assert get(app, url).status in (200, 303)
    claim = conn.execute("SELECT min(id) FROM claims").fetchone()[0]
    assert get(app, "/claim", id=claim).status == 200
    with sqlite3.connect(path) as case:
        activity.set_in_report(case, datetime.now(UTC), f"expert:{name}", True)
        for page in _exports(case, tmp_path)[:2]:  # the scoped bundle leaves the page views out
            assert f'by <span class="said">{name}</span>, from ' in page
    for url in ("/report", "/report/read"):
        assert get(app, url).status == 200


REASONS = (
    'Fits: the owner "deleted" the thread first, so the sender is the "leader".',  # a record's
    "Fits: PETROV is the leader of the group.",  # a contact's name, with no quotation marks
    "Fits: it was sent by Team Leader.",  # a stored name, capitals and all
)


@pytest.mark.parametrize("reason", REASONS)
def test_an_ai_reviewers_reason_is_checked_by_itself(audited, tmp_path, reason):
    """A model's text never counts as a record's words (Claude duet on PR 380)."""
    with sqlite3.connect(tmp_path / "case01.db") as conn:
        audited.backup(conn)
        body = "ok I deleted it, you are the leader"
        _one(conn, f"UPDATE messages SET body = '{body}' WHERE rowid = 1")  # noqa: S608
        _one(conn, "UPDATE contacts SET name = 'the leader' WHERE rowid = 1")
        _one(conn, "UPDATE contacts SET name = 'Team Leader' WHERE rowid = 2")
        ev, claim, run = conn.execute(
            "SELECT i.id, a.claim_id, i.model_run_id FROM evidence_items i"
            " JOIN assumptions a ON a.id = i.assumption_id"
            " WHERE i.stance = 'supports' ORDER BY i.id LIMIT 1"
        ).fetchone()
        conn.execute(
            "INSERT INTO evidence_reviews VALUES"
            " ('rv:1', ?, 1, 'ai', 'ai:m', 'ai_accepted', ?, ?, NULL, '2026-12-24T00:00:00Z')",
            (ev, reason, run),
        )
        conn.commit()
        report = write_report(conn, tmp_path / "report.html").read_text("utf-8")
    app = App(tmp_path / "case01.db", "Dana Reyes", 8765, model_check=None)
    answers = [get(app, "/claim", id=claim), get(app, "/evidence", id=ev)]
    assert [a.status for a in answers] == [200, 200]
    word = "deleted" if "deleted" in reason else "leader"
    notice = f'reason not shown, since it uses the word <span class="withheld-word">{word}</span>'
    pages = [report, *(a.body.decode("utf-8") for a in answers)]
    assert notice in report and notice in pages[2]
    assert not [p for p in pages if "Fits: " in p]


def test_what_a_form_typed_may_be_named_in_its_answer_and_nowhere_else(audited, tmp_path):
    path = tmp_path / "case01.db"
    with sqlite3.connect(path) as conn:
        audited.backup(conn)
    app = App(path, "Dana Reyes", 8765, model_check=None)
    line = "<p>PETROV is \u201cthe leader\u201d of it.</p>"
    answer = ("No person \u201cthe leader\u201d here.", True)
    for form in ({"name": "the leader"}, {"reason": "the leader"}, {"names": "HAL, the leader"}):
        app._keep_typed(form)
        page = app._page()
        assert app._html(page.wrap("Claims", line)).status == 500
        page.flash = answer
        r = app._html(page.wrap("Claims", "<p>x</p>"))
        assert r.status == 200 and "No person \u201c[typed name 1]\u201d here." in r.body.decode()
        assert app._html(page.wrap("Claims", line)).status == 500
        assert app._html(report_said(answer)).status == 200
    app._keep_typed({})
    assert app._html(report_said(answer)).status == 500


@pytest.mark.parametrize("name", ["the leader", "Leader"])
def test_the_answer_to_a_form_lists_the_name_it_was_given(audited, tmp_path, name):
    path = tmp_path / "case01.db"
    with sqlite3.connect(path) as conn:
        audited.backup(conn)
        device = conn.execute("SELECT id FROM devices ORDER BY id LIMIT 1").fetchone()[0]
    app = App(path, "Dana Reyes", 8765, model_check=None)
    for url, form, answer, typed in (
        ("/person/add", {"name": name, "who": "new"}, "Added [", name),
        ("/device/names", {"device": device, "names": f"HAL, {name}"}, "Saved [", f"HAL, {name}"),
    ):
        form["token"] = app.token
        assert app.handle(Request("POST", url, {}, _headers(), form)).status == 303
        page = get(app, "/setup")
        text = page.body.decode("utf-8")
        assert page.status == 200 and answer in text and f"\u201c{q(typed)}\u201d" in text
        line = app._page().wrap("Claims", f"<p>REYES is {name} here.</p>")
        assert app._html(line).status == 500


@pytest.mark.parametrize("name", ["Leader", "the leader", "Team Leader"])
def test_the_line_about_another_tab_names_two_cases_by_label(name):
    line = (
        "<p>Nothing was saved: that page was for the case {}, but {} is open now (it was opened in "
        "another tab or window).</p>"
    )
    labels = Labels(RecordNames(None, typed=[(name, "case name"), ("Leader 2", "case name")]))
    assert labels.write(line.format(name, "Leader 2"))[0] == (
        line.format("[case name 1]", "[case name 2]")
    )
    assert "[case name" in labels.write(line.format("Leader 2", name))[0].split(", but ")[1]


@pytest.mark.parametrize(
    ("field", "name", "line"),
    [
        ("messages.ts_raw", "Deleted", "Time as stored: {} (2026-03-05 07:31:00 UTC)"),
        ("calls.ts_raw", "Deleted", "Time as stored: {} (2026-03-05 07:31:00 UTC)"),
        ("threads.app", "not guilty", "It is on {}, and the claim says SMS"),
        ("threads.app", "not guilty", "It is on {}, stored as"),
    ],
)
def test_a_near_miss_names_a_stored_time_or_app_by_its_label(conn, field, name, line):
    page = f"<p>{line.format(name)}</p>"
    assert _written(page, conn) == page
    _name(conn, field, name)
    new = _written(page, conn)
    check_report_text(new)
    assert name not in new and " 1]" in new


def test_a_word_in_a_tag_is_read_the_same_way(conn):
    _name(conn, "accounts.display_name", "Deleted Account")
    _name(conn, "contacts.name", "the leader")
    label = "<p title='from [account name 1]'>x</p>"
    _one(conn, "UPDATE messages SET locator = 'Deleted Items!4' WHERE rowid = 1")
    place = "<p title='item1 (see the record)'>x</p>"
    assert _written("<p title='item1 Deleted Items!4'>x</p>", conn) == place
    assert _written("<p title='from Deleted Account'>x</p>", conn) == label
    for own in (
        "title='it was deleted'",
        "title='msg:item1:Chats!3 is of the leader'",
        "alt='the leader'",
    ):
        with pytest.raises(InvariantViolation):
            check_report_text(_written(f"<img {own}>", conn))
    # a form's own value and a link are not words a page says
    check_report_text("<input value='the leader'><a href='/x?n=the leader'>y</a>")


def test_a_request_letter_names_no_such_name_and_lists_it_at_its_end(conn):
    _name(conn, "devices.label", "Leader 2")
    text, names = Labels(RecordNames(conn)).text("Device: Leader 2, 5 GB.")
    assert (text, names) == (
        "Device: [phone name 1], 5 GB.",
        "[phone name 1]: \u201cLeader 2\u201d",
    )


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
    with pytest.raises(InvariantViolation, match="1 claim not shown in full"):
        write_report(conn, tmp_path / "after.html")  # a caller that does not ask is told
    assert not (tmp_path / "after.html").exists()
    left_out: dict[str, str] = {}
    text = write_report(conn, tmp_path / "after.html", left_out=left_out).read_text("utf-8")
    ((name, why),) = left_out.items()
    assert name == claim_state(conn, claim).name and "The chat was deleted." in why
    assert f"1 claim not shown in full: {name}." in text.split("<h2>Summary</h2>")[0]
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


def test_the_command_line_names_a_claim_it_could_not_show(
    audited, only_word_refusals, tmp_path, capsys, monkeypatch
):
    path = tmp_path / "case.db"
    with sqlite3.connect(path) as copy:
        audited.backup(copy)
        copy.execute(
            "UPDATE check_results SET detail = detail || ' The chat was deleted.' WHERE rowid = 1"
        )
    copy.close()
    out = tmp_path / "report.html"
    assert cli_main(["report", "--db", str(path), "--out", str(out)]) == 1
    assert "1 claim not shown in full: C" in capsys.readouterr().err and out.exists()
    # the bad line is planted after the audit, which an export refuses first
    monkeypatch.setattr(export, "changed_rows", lambda conn, run: ([], 0))
    bundle = ["export-bundle", "--db", str(path), "--out", str(tmp_path / "b.zip")]
    bundle += ["--by", EXPERT, "--include", "all", "--confirm-counsel-reviewed"]
    # its own code: 1 says that nothing was written, and this bundle was, and is logged
    assert cli_main(bundle) == 3
    err = capsys.readouterr().err
    assert "1 claim not shown in full: C" in err and "The bundle was written" in err
    assert (tmp_path / "b.zip").exists()
    # the same command again: the file is there, so nothing is written
    with pytest.raises(SystemExit, match="already exists") as none:
        cli_main(bundle)
    assert none.value.code not in (0, 3)


def test_a_bundle_whose_report_mabillon_would_not_print_fails_verification(
    conn, only_word_refusals, tmp_path, monkeypatch
):
    out = tmp_path / "b.zip"
    export.export_bundle(conn, out, EXPERT, counsel_confirmed=True, include="all")

    def refuse(*a, **k):  # noqa: ANN002, ANN003, ANN202
        raise InvariantViolation("report says 'leader'")

    monkeypatch.setattr("core.report.html.render_report", refuse)
    (found,) = [f for f in verify_bundle(out) if f.check == "report"]
    assert found.level == FAIL and "report says 'leader'" in found.detail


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
        for expert in ("Leader", "Sam Leader", "the leader"):
            app = App(home=home, expert=expert, port=8765, model_check=None)
            assert get(app, "/cases").status == 200
            form = {"token": app.token, "name": name, "case": name}
            r = app.handle(Request("POST", "/case/open", {}, _headers(), form))
            assert r.status == 303 and app.case is not None
            assert not _pages(app, each=1)[1]


def _decide_everything(conn: sqlite3.Connection, who: str) -> None:
    """One examiner did all there is to do in a case, ran the full audit it then needs, and decided
    on the verdicts."""
    conn.execute("DELETE FROM case_events")  # `_case` writes it straight in, with no log entry
    for (item,) in conn.execute("SELECT id FROM evidence_items ORDER BY id LIMIT 12").fetchall():
        actions.decide_evidence(conn, item, EvidenceStatus.ACCEPTED, who, "seen")
    links = [r[0] for r in conn.execute("SELECT id FROM identity_links ORDER BY id")]
    for lid, status in zip(links, IdentityLinkStatus, strict=False):
        if status != IdentityLinkStatus.PROPOSED:
            actions.decide_identity_link(conn, lid, status, who, "seen")
    account, person = conn.execute(
        "SELECT a.id, p.id FROM accounts a, persons p WHERE NOT EXISTS (SELECT 1 FROM"
        " identity_links l WHERE l.account_id = a.id AND l.person_id = p.id) ORDER BY 1, 2"
    ).fetchone()
    actions.link_account(conn, account, person, who, "as the subpoena says")
    actions.add_person(conn, "Quentin Vale", who)
    device = conn.execute("SELECT id FROM devices ORDER BY id").fetchone()[0]
    actions.name_device(conn, device, ["ITEM 9"], who)
    add_exhibit(conn, "Exhibit 5", "see you there", ExcerptSplit.LINE, who)
    _audit(conn)
    claims = [r[0] for r in conn.execute("SELECT DISTINCT claim_id FROM verdicts")]
    for claim in claims:
        actions.confirm_verdict(conn, claim, who)
    flags.add_flag(conn, claims[0], flags.VERDICT, who, note="not so")
    kept = redecide(conn, who, lambda: datetime.now(UTC) + timedelta(hours=1)).carried
    assert kept, "no sign-off was kept, so its line is not on a page"
    conn.commit()


@pytest.mark.parametrize("name", ["Leader", "leader", "the leader", "Team Leader"])
def test_every_page_of_a_case_an_examiner_of_that_name_decided_opens(conn, tmp_path, name):
    _decide_everything(conn, f"expert:{name}")
    path = tmp_path / "case01.db"
    with sqlite3.connect(path) as copy:
        conn.backup(copy)
    copy.close()
    app = App(path, "Dana Reyes", 8765, model_check=None)
    assert not _pages(app, each=1)[1]
    text = "".join(_open_everywhere(sqlite3.connect(path), tmp_path, name))
    for line in ("nothing it rests on changed) by", "<b>confirmed</b> by", "Pasted by"):
        assert line in text


# Where a name stands in a plain sentence, so it can't be marked there: a page prints the sentence
# later. Each has its place in `_TYPED`.
IN_WORDS = {
    ("core/casework/cloud.py", "choose"): "for every model step, attested by {} on 2026-12-24; if",
    ("core/audit/testability.py", "mark"): "accepted by examiner ({})",
    ("core/audit/testability.py", "used_repairs"): "later rejected by {}, so the next audit",
    ("core/review/status.py", "signoff"): (
        "Verdict confirmed by {}, 2026. Verdict overridden by {}. Verdict confirmed (kept from the "
        "earlier run: nothing it rests on changed) by {}, 2026-12-24 10:00 UTC."
    ),
    ("core/audit/rules.py", "_name"): (
        "Rule 5: an expert ({}) overruled the claim search. The decision of an expert ({}), who "
        "was asked. An expert ({}) was asked"
    ),
    ("ui/records.py", "by"): "",  # the name for the pages that call it, which mark it
    # the browser's title, which cannot cite: a name that holds a word Mabillon never prints of its
    # own stays out of it (`_wrap`)
    ("ui/activity_page.py", "_whole_case"): "",
}


def test_every_line_that_names_who_did_something_marks_the_name():
    """The stored form ("expert:Leader") is found wherever it stands. Without its role a name is
    found only where it is marked (`typed`) or in a place of `_TYPED`."""
    root, bare = Path(__file__).parents[1], set()
    for path in (p for d in ("core", "ui", "cli") for p in (root / d).rglob("*.py")):
        if "case02" in path.name:
            continue
        name, todo = path.relative_to(root).as_posix(), [(ast.parse(path.read_text("utf-8")), "")]
        while todo:
            node, function = todo.pop()
            if isinstance(node, ast.FunctionDef):
                function = node.name
            if isinstance(node, ast.Call):
                called = ast.unparse(node.func)
                if called in ("typed", "said"):
                    continue
                strips = called.endswith(".removeprefix") and ast.unparse(node.args[0]) in (
                    "'expert:'",
                    "'counsel:'",
                )
                if strips or called == "screen_records.by":
                    bare.add((name, function))
            todo += [(child, function) for child in ast.iter_child_nodes(node)]
    assert bare == set(IN_WORDS)
    for name in ("Leader", "the leader", "Team Leader"):
        labels = Labels(RecordNames(None, typed=[(name, "examiner")]))
        for line in IN_WORDS.values():
            new = labels.write(f"<p>{line.format(*[name] * 3)}</p>")[0]
            assert new == f"<p>{line.format(*['[examiner 1]'] * 3)}</p>"


def _headers() -> dict[str, str]:
    return {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}


def test_a_file_that_was_not_imported_is_named_and_a_passphrase_is_never_kept(tmp_path):
    app = App(home=tmp_path, expert="Dana Reyes", port=8765, model_check=None)
    secret = "my leader dog"
    form = {"token": app.token, "name": "C1", "passphrase": secret, "note": "a leader"}
    app.handle(Request("POST", "/case/new", {}, _headers(), form))
    assert app._typed == ["a leader"]
    for path, fields in (
        ("/case/passphrase", ("current", "new", "new2")),
        ("/case/unlock", ("passphrase", "recovery")),
        ("/cloud/key", ("api_key", "key")),
    ):
        app.handle(Request("POST", path, {}, _headers(), dict.fromkeys(fields, secret)))
        assert secret not in repr(app._typed)
    assert get(app, "/setup").status == 200
    body, ctype = multipart({"token": app.token, "kind": "govdoc"}, "Leader.pdf", b"%PDF-1.4 no")
    req = Request("POST", "/case/import", {}, {**_headers(), "content-type": ctype}, {})
    app.handle_upload(req, io.BytesIO(body), len(body))
    page = get(app, "/setup")
    text = page.body.decode("utf-8")
    assert page.status == 200 and "Mabillon cannot open [typed name 1]" in text
    assert '\u201c<span class="q">Leader.pdf</span>\u201d' in text
    # and at the field it was chosen in, as the file's own name
    assert 'Mabillon cannot open <span class="q">Leader.pdf</span>. Nothing was added' in text


# What the left-out account is called, and what the left-out messages say.
SAME_WORDS = {
    "the same words": ("Deleted Account", ["Deleted Account"]),
    "the name inside the quote": ("Deleted Account", ["ask Deleted Account about it"]),
    "the quote inside the name": ("Deleted Account Two", ["Deleted Account"]),
    "each said again": ("Deleted Account", ["Deleted Account", "Deleted Account", "deleted it"]),
}


@pytest.mark.parametrize("how", SAME_WORDS)
def test_a_left_out_name_and_a_left_out_quote_may_say_the_same(
    tmp_path, only_word_refusals, monkeypatch, how
):
    """A scoped bundle lists both, as two items: its own check read them as one listed twice and
    refused the export (Claude review on PR 364)."""
    name, bodies = SAME_WORDS[how]
    conn = _case(tmp_path)
    _audit(conn)
    export.export_bundle(conn, tmp_path / "first.zip", EXPERT, counsel_confirmed=True)
    with zipfile.ZipFile(tmp_path / "first.zip") as z:
        kept = {
            t: {
                json.loads(x)["id"]
                for x in export.jsonl_lines(z.read(f"tables/{t}.jsonl").decode())
            }
            for t in ("accounts", "messages")
        }
    accounts = [i for (i,) in conn.execute("SELECT id FROM accounts ORDER BY id")]
    account = next(i for i in accounts if i not in kept["accounts"])
    left = [i for (i,) in conn.execute("SELECT id FROM messages ORDER BY id")]
    left = [i for i in left if i not in kept["messages"]][: len(bodies)]
    assert len(left) == len(bodies)
    conn.execute("UPDATE accounts SET display_name = ? WHERE id = ?", (name, account))
    for i, body in zip(left, bodies, strict=True):
        conn.execute("UPDATE messages SET body = ? WHERE id = ?", (body, i))
    said = "; ".join(f"the whole message reads '{b}'" for b in bodies)
    line = f" {name} sent it, and {name} again: {said}; {said}."
    run = ContactCheck.run

    def names_them(self: ContactCheck, *args: Any) -> CheckResult:
        r = run(self, *args)
        return r.model_copy(update={"detail": r.detail + line})

    monkeypatch.setattr(ContactCheck, "run", names_them)
    _audit(conn)
    # counsel confirms the export from this text, so it holds every name and quote that goes out
    log = conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()
    text = export.preview(conn, ())
    assert f'account name "{name}"' in text
    assert all(f'quoted words "{b}"' in text for b in bodies)
    assert "records left out" not in export.preview(conn, export.PARTS)
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone() == log
    scoped = _exports(conn, tmp_path)[2]
    conn.close()
    found = {f.check: f for f in verify_bundle(tmp_path / "scoped.zip") if f.level == FAIL}
    assert "scope" not in found, found["scope"].detail
    with zipfile.ZipFile(tmp_path / "scoped.zip") as z:
        lines = [json.loads(x) for x in export.jsonl_lines(z.read(export.WITHHELD).decode())]
    listed = [(w["of"], w["name"]) for w in lines if w["kind"] == "name"]
    want = {("account name", name), *(("quoted words", b) for b in bodies)}
    assert sorted(listed) == sorted(want)  # each once
    assert "[account name of a record this bundle leaves out 1] sent it" in scoped
    assert not FORBIDDEN_WORDS.search(_own(scoped))


def test_a_line_this_mabillon_does_not_know_names_the_commit_of_another_format():
    """A bundle of a later format may list what this one does not know, as 1.4.0's names are to a
    check from before it (CodeRabbit on PR 380)."""
    line = json.dumps({"kind": "from a later format"}) + "\n"
    said = []
    for version in ("9.9.9", export.BUNDLE_VERSION):
        held, out = io.BytesIO(), verify._Out()
        with zipfile.ZipFile(held, "w") as z:
            z.writestr(export.WITHHELD, line)
        manifest = {"bundle_version": version, "exported_with": {"build": {"commit": "abc123"}}}
        with sqlite3.connect(":memory:") as none, zipfile.ZipFile(held) as z:
            assert verify._withheld(none, z, manifest, out) is None
        (f,) = out.items
        assert (f.level, f.check) == (FAIL, "scope")
        said.append(f.detail)
    assert "format 9.9.9" in said[0] and "commit abc123" in said[0]
    assert said[1] == "withheld.jsonl line 1 is not a withheld item or entry"


def test_a_left_out_names_kind_is_one_an_export_writes_and_is_never_markup(conn):
    """A crafted bundle could name a kind of its own, and the report printed it as it stood
    (CodeRabbit on PR 388)."""
    markup = "<img src=x onerror=alert(1)>"
    name = {"kind": "name", "before": "", "name": "Deleted Account", "after": ""}
    for of in (*(kind for *_, kind in NAME_FIELDS), "examiner", "name", QUOTE):
        assert verify._withheld_line({**name, "of": of})
    for of in (markup, "person <b>", "", "Person", ["person"], None):
        assert not verify._withheld_line({**name, "of": of})
    # and where it is printed, whatever reached it
    left_out = [{**name, "of": markup}]
    page = Labels(RecordNames(conn, left_out=left_out)).page("<p>Sent by Deleted Account.</p>")
    assert "&lt;img" in page and "<img" not in page

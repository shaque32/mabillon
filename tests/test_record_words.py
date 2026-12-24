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
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

import eval.run_pipeline as rp
from cli.main import main as cli_main
from core import pipeline
from core.audit.checks.base import CaseData
from core.audit.checks.identity import ContactCheck
from core.audit.invariants import WORDS, InvariantViolation, check_report_text
from core.audit.record_words import RecordWords
from core.bundle import export
from core.bundle.verify import FAIL, PASS, verify_bundle
from core.contracts import AssumptionParams, CheckOutcome, EvidenceStatus
from core.report.fmt import e, q, said
from core.report.html import write_report
from core.report.own_names import quote_names
from core.review import actions, activity
from core.review.redecide import redecide
from core.review.status import claim_state
from eval.simulated_expert import GoldKey
from tests.test_start_case import get, multipart
from ui.app import App, Request, report_said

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


PLAIN = ("not guilty", "the leader", "was deleted", "deleted messages.", "Deleted messages")
SAID = (
    "REYES is not guilty.",
    "He is the leader of it.",
    "The chat was deleted.",
    "It shows deleted messages.",
    "Deleted messages were found.",
)


@pytest.mark.parametrize(
    "field",
    "attachments.file_name sources.file_name govdoc_paragraphs.label accounts.app calls.app "
    "messages.ts_raw devices.model contacts.name threads.title messages.body".split(),
)
def test_a_value_of_ordinary_words_never_lets_mabillon_say_them_unmarked(conn, field):
    table, column = field.split(".")
    for value, own in zip(PLAIN, SAID, strict=True):
        _one(
            conn,
            f"UPDATE {table} SET {column} = '{value}' "  # noqa: S608
            f"WHERE rowid = (SELECT min(rowid) FROM {table})",
        )
        with pytest.raises(InvariantViolation):
            check_report_text(f"<p>{own}</p>", conn)
        # nor is it given quotation marks, which would make it read as the record's
        assert quote_names(f"<p>{own}</p>", conn) == f"<p>{own}</p>"
        # in quotation marks the words of a long text count, a name's do not
        marked = f"<p>PETROV is \u201c{value}\u201d of it.</p>"
        if field == "messages.body":
            check_report_text(marked, conn)
        else:
            with pytest.raises(InvariantViolation):
                check_report_text(marked, conn)


def test_a_name_that_is_the_word_and_a_mark_is_never_put_in_quotation_marks(conn):
    _one(conn, "UPDATE contacts SET name = 'deleted.' WHERE rowid = 1")
    own = "<p>The chat was deleted.</p>"
    assert quote_names(own, conn) == own
    with pytest.raises(InvariantViolation):
        check_report_text(quote_names(own, conn), conn)


def test_a_name_gets_quotation_marks_only_where_a_page_prints_it_as_a_name(conn):
    app, number = conn.execute("SELECT app, identifier FROM accounts LIMIT 1").fetchone()
    _one(conn, "UPDATE accounts SET display_name = 'the leader' WHERE rowid = 1")
    _one(conn, "UPDATE accounts SET display_name = 'the leader' WHERE display_name IS NOT NULL")
    named = f"<p>Sent by {e(app)} {e(number)} (the leader). REYES is not the leader.</p>"
    shown = quote_names(named, conn)
    assert "(\u201cthe leader\u201d). REYES is not the leader." in shown
    for page in (named, shown):  # the marks change nothing for the check
        with pytest.raises(InvariantViolation, match="not the leader"):
            check_report_text(page, conn)


def test_words_on_both_sides_of_a_citation_are_one_text(conn):
    """The check leaves a cited span out and reads what stands around it as one text, so a name
    that looks alone between two tags is not (Claude duet on PR 380)."""
    typed = ["the leader"]
    records = RecordWords(conn, WORDS, typed)
    for page in (
        f"<p>REYES is {q('x')}the leader</p>",
        f"<p>REYES is {q('x')} the leader</p>",
        f"<p>the leader{said('x')} is REYES</p>",
    ):
        assert quote_names(page, conn, typed, records) == page
        with pytest.raises(InvariantViolation):
            check_report_text(page, records=records)
    alone = "<td>the leader</td>"  # also with nothing else in the cell: a page prints it as said()
    assert quote_names(alone, conn, typed, records) == alone
    with pytest.raises(InvariantViolation):
        check_report_text(alone, records=records)


def _left_out_of_every_output(conn, folder, claim, words, monkeypatch) -> None:  # noqa: ANN001
    """The claim is named as left out of the report and the bundle, and no page prints the words."""
    monkeypatch.setattr(export, "changed_rows", lambda conn, run: ([], 0))  # planted by hand
    left_out: dict[str, str] = {}
    report = write_report(conn, folder / "report.html", left_out=left_out).read_text("utf-8")
    assert list(left_out) == [claim_state(conn, claim).name]
    out = folder / "all.zip"
    export.export_bundle(conn, out, EXPERT, counsel_confirmed=True, include="all")
    with zipfile.ZipFile(out) as z:
        bundled = z.read(export.REPORT).decode("utf-8")
    path = folder / "case01.db"
    with sqlite3.connect(path) as copy:
        conn.backup(copy)
    r = get(App(path, "Dana Reyes", 8765, model_check=None), "/claim", id=claim)
    assert r.status == 500 and b"page withheld" in r.body
    for page in (report, bundled):
        assert words not in " ".join(re.sub(r"[\"\u201c\u201d]", "", _own(page)).split())


def _own(page: str) -> str:
    """What a page says outside cited and typed spans, with no tags."""
    page = re.sub(r'<span class="(?:q|said)">[^<]*</span>', "", page)
    return html.unescape(re.sub(r"<[^>]*>", "", page))


def test_a_name_beside_a_tag_never_lets_a_piece_of_a_line_through(
    conn, only_word_refusals, tmp_path, monkeypatch
):
    """An id in the line is printed as a tag, so the words before it are a piece of their own,
    equal to the examiner's name (Claude duet on PR 380)."""
    claim, aid = conn.execute("SELECT claim_id, id FROM assumptions ORDER BY id LIMIT 1").fetchone()
    person = conn.execute("SELECT id FROM persons WHERE id LIKE 'person:dev:%' LIMIT 1").fetchone()
    _one(
        conn,
        f"UPDATE assumptions SET text = 'the leader {person[0]} sent the message' "  # noqa: S608
        f"WHERE id = '{aid}'",
    )
    item = conn.execute("SELECT id FROM evidence_items ORDER BY id LIMIT 1").fetchone()[0]
    actions.decide_evidence(conn, item, EvidenceStatus.OPEN, "expert:the leader", "look again")
    conn.commit()
    _left_out_of_every_output(conn, tmp_path, claim, "the leader sent the message", monkeypatch)


@pytest.mark.parametrize("field", ["contacts.name", "accounts.display_name", "threads.title"])
def test_a_name_in_quotation_marks_counts_only_in_a_fixed_line(
    conn, only_word_refusals, tmp_path, monkeypatch, field
):
    """Any sentence can put a name's words in quotation marks (Claude duet on PR 380)."""
    table, column = field.split(".")
    _one(
        conn,
        f"UPDATE {table} SET {column} = 'the leader' "  # noqa: S608
        f"WHERE rowid = (SELECT min(rowid) FROM {table})",
    )
    claim, aid = conn.execute("SELECT claim_id, id FROM assumptions ORDER BY id LIMIT 1").fetchone()
    _one(
        conn,
        f"UPDATE assumptions SET text = 'PETROV is \"the leader\" of the cell' WHERE id = '{aid}'",
    )
    _left_out_of_every_output(conn, tmp_path, claim, "PETROV is the leader", monkeypatch)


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
        check_report_text(page, conn)
        check_report_text(quote_names(page, conn), conn)
    assert CheckOutcome.PASS in seen and len(seen) > 1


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
        own = re.sub(r'<span class="(?:q|said)">[^<]*</span>', "", page)
        assert not said_there.search(html.unescape(re.sub(r"<[^>]*>", "", own)))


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
    assert get(app, "/report").status == 200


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


def test_a_typed_text_counts_only_in_quotation_marks(conn):
    own = "<p>He is the leader of it.</p>"
    with pytest.raises(InvariantViolation):
        check_report_text(own, conn, typed=["the leader"])
    check_report_text("<p>No person 'the leader' here.</p>", conn, typed=["the leader"])


def test_what_a_form_typed_may_be_quoted_in_its_answer_and_nowhere_else(audited, tmp_path):
    path = tmp_path / "case01.db"
    with sqlite3.connect(path) as conn:
        audited.backup(conn)
    app = App(path, "Dana Reyes", 8765, model_check=None)
    line = "PETROV is \u201cthe leader\u201d of it."
    answer = ("No person \u201cthe leader\u201d here.", True)
    for form in ({"name": "the leader"}, {"reason": "the leader"}):
        app._keep_typed(form)
        page = app._page()
        assert app._html(page.wrap("Claims", f"<p>{line}</p>")).status == 500
        page.flash = answer
        assert app._html(page.wrap("Claims", "<p>x</p>")).status == 200
        assert app._html(page.wrap("Claims", f"<p>{line}</p>")).status == 500
        assert app._html(report_said(answer)).status == 200
    app._keep_typed({})
    assert app._html(report_said(answer)).status == 500


@pytest.mark.parametrize("name", ["the leader", "Leader"])
def test_the_answer_to_a_form_says_the_name_it_was_given(audited, tmp_path, name):
    path = tmp_path / "case01.db"
    with sqlite3.connect(path) as conn:
        audited.backup(conn)
        device = conn.execute("SELECT id FROM devices ORDER BY id LIMIT 1").fetchone()[0]
    app = App(path, "Dana Reyes", 8765, model_check=None)
    for url, form, answer in (
        ("/person/add", {"name": name}, f"Added {name}. "),
        ("/device/names", {"device": device, "names": f"HAL, {name}"}, f"Saved HAL, {name}. "),
    ):
        form["token"] = app.token
        assert app.handle(Request("POST", url, {}, _headers(), form)).status == 303
        page = get(app, "/setup")
        assert page.status == 200 and answer in page.body.decode("utf-8")
        line = app._page().wrap("Claims", f"<p>REYES is {name} here.</p>")
        assert app._html(line).status == 500


def test_a_word_in_a_tag_is_read_the_same_way(conn):
    _one(conn, "UPDATE accounts SET display_name = 'Deleted Account' WHERE rowid = 1")
    check_report_text("<p title='from Deleted Account'>x</p>", conn)
    with pytest.raises(InvariantViolation):
        check_report_text("<p title='it was deleted'>x</p>", conn)
    _one(conn, "UPDATE contacts SET name = 'the leader' WHERE rowid = 1")
    for own in (
        "title='REYES is the leader'",
        "title='HAL, the leader'",
        "value='he, the leader is'",
    ):
        with pytest.raises(InvariantViolation):  # a name in a sentence, also in a tag
            check_report_text(f"<input {own}>", conn)
    for name in ("title='the leader'", "value='the leader'", "value='HAL, the leader'"):
        check_report_text(f"<input {name}>", conn)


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
    assert cli_main(bundle) == 1
    assert "1 claim not shown in full: C" in capsys.readouterr().err
    assert (tmp_path / "b.zip").exists()


@pytest.mark.parametrize("include", ["all", None])
def test_a_bundle_with_such_names_renders_the_same_report_again(
    closed_account, only_word_refusals, tmp_path, include
):
    conn, _ = closed_account
    out = tmp_path / "b.zip"
    export.export_bundle(conn, out, EXPERT, counsel_confirmed=True, include=include)
    (found,) = [f for f in verify_bundle(out) if f.check == "report"]
    assert (found.level, found.detail[:21]) == (PASS, "the report is exactly")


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


@pytest.mark.parametrize("name", ["Leader", "leader", "the leader"])
def test_the_claims_an_examiner_of_that_name_signed_are_all_shown(conn, tmp_path, name):
    who = f"expert:{name}"
    for (item,) in conn.execute("SELECT id FROM evidence_items ORDER BY id LIMIT 12").fetchall():
        actions.decide_evidence(conn, item, EvidenceStatus.ACCEPTED, who, "seen")
    redecide(conn, who)
    for (claim,) in conn.execute("SELECT DISTINCT claim_id FROM verdicts").fetchall():
        actions.confirm_verdict(conn, claim, who)
    conn.commit()
    path = tmp_path / "case.db"
    with sqlite3.connect(path) as copy:
        conn.backup(copy)
    copy.close()
    write_report(conn, tmp_path / "report.html")  # raises if a claim is left out
    for reader in ("Dana Reyes", name):
        app = App(path, reader, 8765, model_check=None)
        assert not _pages(app, each=1)[1]


def _headers() -> dict[str, str]:
    return {"host": "127.0.0.1:8765", "origin": "http://127.0.0.1:8765"}


def test_a_file_that_was_not_imported_is_named_and_a_passphrase_is_never_kept(tmp_path):
    app = App(home=tmp_path, expert="Dana Reyes", port=8765, model_check=None)
    secret = "my leader dog"
    form = {"token": app.token, "name": "C1", "passphrase": secret, "note": "a leader"}
    app.handle(Request("POST", "/case/new", {}, _headers(), form))
    assert app._typed == [] and app._typed_text == ["a leader"]
    for path, fields in (
        ("/case/passphrase", ("current", "new", "new2")),
        ("/case/unlock", ("passphrase", "recovery")),
        ("/cloud/key", ("api_key", "key")),
    ):
        app.handle(Request("POST", path, {}, _headers(), dict.fromkeys(fields, secret)))
        assert secret not in repr((app._typed, app._typed_text))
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
    """Where a page prints the name with no quotation marks, but for a contact's own exported line
    ("name: number")."""
    text = re.sub(r"<blockquote.*?</blockquote>|<textarea.*?</textarea>", "", page, flags=re.S)
    text = re.sub(rf'<span class="q">{NAME}: [^<]*</span>', "", text)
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
        # the line Mabillon writes for a call, with and with no number
        (
            q(f"Incoming call from {number} ({NAME}) to unknown, 5 s"),
            q(f"Incoming call from {number} (\u201c{NAME}\u201d) to unknown, 5 s"),
        ),
        (q(f"outgoing call from x to {NAME}"), q(f"outgoing call from x to \u201c{NAME}\u201d")),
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


def test_a_message_that_is_just_the_name_is_cited_word_for_word(closed_account):
    conn, _ = closed_account
    with sqlite3.connect(":memory:") as copy:
        conn.backup(copy)
        body = f"a call from {NAME} came"
        _one(copy, f"UPDATE messages SET body = '{body}' WHERE rowid = 1")  # noqa: S608
        for cited in (q(NAME), q(body)):
            assert quote_names(f"<p>{cited}</p>", copy) == f"<p>{cited}</p>"
        # no text holds the line Mabillon writes for a call, so it is still marked
        line = f"Incoming call from 5551234 ({NAME}) to unknown, 5 s"
        assert quote_names(q(line), copy) == q(line.replace(NAME, f"\u201c{NAME}\u201d"))
        # in Mabillon's own sentence it is still a name
        assert quote_names(f"<p>By {NAME}.</p>", copy) == f"<p>By \u201c{NAME}\u201d.</p>"


def test_a_sentence_of_the_document_is_cited_word_for_word_across_a_line_break(closed_account):
    conn, _ = closed_account
    number = conn.execute(
        "SELECT identifier FROM accounts WHERE display_name = ? LIMIT 1", (NAME,)
    ).fetchone()[0]
    said = f"On May 3 the phone took a call from {NAME} at 3 p.m. to say so, see {number} ({NAME})"
    # a sentence is never a call's line, also where no stored text holds it
    assert quote_names(q(said), conn) == q(said)
    with sqlite3.connect(":memory:") as copy:
        conn.backup(copy)
        text = said.replace("Deleted Account", "Deleted\nAccount")
        _one(copy, f"UPDATE govdoc_paragraphs SET text = '{text}' WHERE rowid = 1")  # noqa: S608
        for cited in (NAME, said, f"{number} ({NAME})"):
            assert quote_names(q(cited), copy) == q(cited)

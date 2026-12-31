"""Step 1 of Set up and run (ui/setup_page.py): the government's document and the phone reports.

Each file keeps in view what it cannot show: an export format Mabillon was not tested with, a
report that cannot show that something is absent, an import with something to review. Who made it,
its SHA-256 and the way to remove a wrongly imported one fold away under it.

The import is the one form in ui/ that is written by hand, because it carries a file: its token,
case and kind come before the file, so the server checks them before it writes a byte
(ui/app.py handle_upload)."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from pathlib import PurePath

from core.casework.remove import NOT_CLEARED, to_wipe
from core.ingest import coverage as import_coverage
from core.ingest import tested
from core.report.fmt import e, q, typed
from core.report.html import COVERAGE, EXTRACTION, SOURCE_KIND, format_notice, sources
from ui import parts as k
from ui import standing as S
from ui import zone_question
from ui.icons import icon
from ui.pages import NO_ENTER, Page, _select
from ui.setup_case import Refused, Setup, Shown, at

# An untested format's notice in one line: its own opening words and its check step
# (core/ingest/tested.py), so it cannot drift from the whole notice in the file's fold.
UNTESTED_SHORT = tested.NOT_TESTED.split(":", 1)[0] + ". " + tested.CHECK_STEP.strip()

# the report prints these under a heading, Coverage; here each stands on its own
_COVERAGE = {**COVERAGE, "unknown": "Coverage not known (cannot show absence)"}

_ACCEPT = {"govdoc": ".pdf", "report": ".xlsx,.pdf,.ufdr,.zip,.xml"}
# what a file of each kind should have been, for one that could not be opened
_SHOULD_BE = {
    ".xlsx": "an Excel workbook",
    ".pdf": "a PDF",
    ".ufdr": "a UFDR report",
    ".zip": "a ZIP file",
    ".xml": "an XML report",
}


def step(page: Page, conn: sqlite3.Connection, s: Setup) -> Shown:
    srcs = sources(conn)
    docs = [x for x in srcs if x[1] == "govdoc"]
    reports = [x for x in srcs if x[1] != "govdoc"]
    both = bool(docs and reports)
    solid = not s.asks_first
    rows = "".join(
        _document(page, conn, s, x) if x[1] == "govdoc" else _report(page, conn, s, x)
        for x in (*docs, *reports)
    )
    out = "" if both else (
        "<p>Mabillon checks what the document says against the phones' own records. It needs both."
        "</p>"
    )  # fmt: skip
    out += k.limit(e(NOT_CLEARED)) if to_wipe(conn) else ""
    out += "".join(k.limit(e(r.text)) for r in s.ready if r.held)
    out += f"<ul class='su-files'>{rows}</ul>" if rows else ""
    # asked right after the import: over the files until every phone has its answer
    ask = zone_question.section(conn, page, at(S.FILES), s.wait if s.locked else "")
    if both:
        files = _card(out + _cannot_show(conn) + _more_files(page, s) + _copies(s))
        if s.zones and not s.locked:
            whose = "the phone's" if len(reports) == 1 else "each phone's"
            says = f"answer the question about {whose} time zone"
            return Shown(says, ask + files, s.onward(S.FILES, solid=False))
        return Shown(_all_in(len(docs), len(reports)), files + ask, s.onward(S.FILES))
    if not docs:
        out += _import(
            page,
            s,
            "govdoc",
            "The government's document",
            "The document to check, usually an affidavit, as a PDF.",
            "Import the document",
            solid,
        )
    if not reports:
        out += _import(
            page,
            s,
            "report",
            "Phone reports, one for each phone",
            _REPORTS,
            "Import the report",
            solid and bool(docs),
        )
    if reports:
        out += _more_files(page, s, document=False)
    out += (
        "<p class='su-foot'>The files stay on this computer. Whether excerpts of them go to a "
        "cloud AI is your choice, in step 2. Mabillon works on a copy: your original files are "
        "not changed.</p>"
    )
    if docs:
        says = "add at least one phone report"
        out += _another_document(page, s)
    elif reports:
        says = "add the government's document"
    else:
        says = "add the files"
    return Shown(says, _card(out + _copies(s)) + ask)


# the formats Mabillon was tested with, from the list their notices come from
_TESTED = k.listed(f"{kind.upper()} report version {v}" for kind, v in sorted(tested.TESTED))
_REPORTS = (
    f"Cellebrite Excel, PDF or UFDR, or Magnet AXIOM XML or Excel.<br>Tested: {e(_TESTED)} only."
)


def _card(body: str) -> str:
    return f"<section class='k-card su-step' aria-label='Files'>{body}</section>"


def _all_in(docs: int, reports: int) -> str:
    """How many files are in: "the document and 2 phone reports are in"."""
    doc = "the document" if docs == 1 else k.count(docs, "document")
    return f"{doc} and {k.count(reports, 'phone report')} are in"


# ---------------------------------------------------------------- what the files cannot show


def held_words(held: S.Held) -> str:
    """ "1 document, 2 phone reports"; what a case still lacks is said, too."""
    docs, reports = len(held.documents), held.reports
    if not docs and not reports:
        return "The government's document, and a report from each phone"
    doc = k.count(docs, "document") if docs else "no document yet"
    rep = k.count(reports, "phone report") if reports else "no phone report yet"
    return f"{doc}, {rep}" if docs else f"{rep}, {doc}"


def limits(conn: sqlite3.Connection, held: S.Held, whole: bool = False) -> list[tuple[str, str]]:
    """What the case's phone reports cannot show, and what an import left to review: a mark and a
    line for each, to stand by the Files step wherever it is listed. whole: with the reason."""
    out = []
    n, m = held.untested, held.reports
    if n:
        some = f"{n:,} of {k.count(m, 'phone report')}: " if n < m else ""
        short = e(UNTESTED_SHORT)
        out.append(("flask", f"{some}{short[0].lower()}{short[1:]}" if some else short))
    if held.curated or held.unknown:
        out.append(("info", e(_absence(held, whole))))
    review = sum(1 for x in sources(conn) if x[1] != "govdoc" and _import_says(conn, x[0])[0])
    if review:
        what = "One import has" if review == 1 else f"{review:,} imports have"
        out.append(("info", f"{what} something to review."))
    return out


def _absence(held: S.Held, whole: bool) -> str:
    """Why the reports cannot show that something is absent."""
    n = held.curated or held.unknown
    if n < held.reports:
        return S.coverage_limit(held)
    they, reports = ("it", "report") if n == 1 else ("they", "reports")
    end = f"{they} cannot show that something is absent."
    if not held.curated:
        return f"Coverage not known: {end}"
    if not whole:
        return f"Curated {reports}: {end}"
    them = "it" if n == 1 else "them"
    return f"Curated {reports}: whoever made {them} chose which records went in, so {end}"


def _cannot_show(conn: sqlite3.Connection) -> str:
    held = S.held(conn)
    if held.curated:
        said = (
            "A curated report holds only what its maker chose. A message missing from it may "
            "still be on the phone."
        )
    elif held.unknown:
        said = e(S.coverage_limit(held))
    else:
        return ""
    return f"<p class='su-foot'>{said}</p>"


# ---------------------------------------------------------------- a file that is in


def _file(
    mark: str, name: str, count: str, body: str, facts: list[tuple[str, str]], gone: str
) -> str:
    """One file: its name, how much it holds, its limits, then its details in a fold."""
    title = "Details, SHA-256, or remove this file" if gone else "Details and SHA-256"
    return (
        f"<li class='su-got'>{icon(mark)}<div><div class='su-top'><h2>{q(name)}</h2>"
        f"<span class='n'>{count}</span></div>{body}<details><summary>{title}<span class='vh'>: "
        f"{q(name)}</span></summary>{k.facts(facts)}{gone}</details></div></li>"
    )


def _kept(source: tuple) -> list[tuple[str, str]]:
    """The facts every file has: its id (made from its name), when it came in, its SHA-256."""
    sid, sha, at_utc = source[0], source[5], source[8]
    return [
        ("Id", f"<span class='mono'>{q(sid)}</span>"),
        ("Imported", f"{e(k.clock(at_utc))} \u00b7 {e(k.utc(at_utc))}"),
        ("SHA-256", f"<span class='mono'>{e(sha)}</span>"),
    ]


def _document(page: Page, conn: sqlite3.Connection, s: Setup, source: tuple) -> str:
    sid, name = source[0], source[4]
    row = conn.execute(
        "SELECT id, title, doc_kind FROM govdocs WHERE source_id = ?", (sid,)
    ).fetchone()
    title, kind, n, scanned = "", "", 0, []
    if row is not None:
        title, kind = str(row[1]), str(row[2])
        n = conn.execute(
            "SELECT COUNT(DISTINCT para_no) FROM govdoc_paragraphs WHERE govdoc_id = ?", (row[0],)
        ).fetchone()[0]
        scanned = [
            p
            for (p,) in conn.execute(
                "SELECT DISTINCT page FROM govdoc_paragraphs WHERE govdoc_id = ? AND ocr = 1"
                " ORDER BY page",
                (row[0],),
            )
        ]
    parts = left_out(conn, sid)
    said = k.count(n, "paragraph")
    said += f"; {k.listed(parts)} left out (listed in the audit log)" if parts else ""
    scan = ""
    if scanned:
        pages = f"page{'s' if len(scanned) > 1 else ''} {k.listed(map(str, scanned))}"
        scan = k.limit(
            f"Read from a scan by text recognition: {pages}. Check those words against the "
            "document itself."
        )
    return _file(
        "doc",
        name,
        k.count(n, "paragraph"),
        f"<p>The government's document: {q(title)}</p>{scan}",
        [("Kind", q(kind)), ("Import", e(said)), *_kept(source)],
        _remove(page, conn, s, sid, name),
    )


def left_out(conn: sqlite3.Connection, sid: str) -> list[str]:
    """The lines the document's reader took for a header, a footer or a footnote mark, counted, as
    its import logged them (core/casework/cases.py)."""
    lines: list[dict[str, object]] = []
    for (payload,) in conn.execute(
        "SELECT payload_json FROM audit_log WHERE action = 'case.import' ORDER BY seq"
    ):
        entry = json.loads(payload)
        if entry.get("source_id") == sid:
            lines = list(entry.get("left_out") or [])
    marks = sum(1 for x in lines if x.get("why") == "footnote mark")
    edge = len(lines) - marks
    return [
        *([k.count(edge, "header or footer line")] if edge else []),
        *([k.count(marks, "footnote mark")] if marks else []),
    ]


def _report(page: Page, conn: sqlite3.Connection, s: Setup, source: tuple) -> str:
    sid, kind, fidelity, extraction, name, _sha, tool, version, _at = source
    phones = [
        q(label or did)
        for did, label in conn.execute(
            "SELECT id, label FROM devices WHERE source_id = ? ORDER BY id", (sid,)
        )
    ]
    how = {"unknown": ", extraction type not known", "not_applicable": ""}.get(
        extraction, f", {EXTRACTION.get(extraction, extraction).lower()} extraction"
    )
    what = e(f"{SOURCE_KIND.get(kind, kind)}{how}")
    body = f"<p>{', '.join(phones)}&nbsp;\u00b7 {what}</p>" if phones else f"<p>{what}</p>"
    facts = [("Made by", k.made_by(tool, version))]
    form = tested.for_source(conn, sid)
    if form is not None and form.tested:
        body += format_notice(form)
    elif form is not None:
        body += k.limit(f"<strong>{e(UNTESTED_SHORT)}</strong>", "flask")
        facts.append(("Format", format_notice(form)))
    body += k.limit(e(_COVERAGE.get(fidelity, fidelity)))
    if sid in s.late:
        body += k.limit("Added after the last audit: no verdict rests on it yet.")
    records = s.records.get(sid, 0)
    says, quiet = _import_says(conn, sid)
    note = _records_note(conn, sid, records)
    if says or "not stored as records" in note:
        # rows that were not read, or items to look at: in view, with why the counts differ
        body += k.note(says + (f"<p>{e(note)}.</p>" if note else ""))
    elif quiet or note:
        facts.append(("Import", " ".join(x for x in (quiet, f"{e(note)}." if note else "") if x)))
    c = import_coverage.summary(conn, sid)
    if c is not None and c.unusable_time is not None:
        body += k.limit(_note(c.unusable_time))
    return _file(
        "phone",
        name,
        k.count(records, "record"),
        body,
        [*facts, *_kept(source)],
        _remove(page, conn, s, sid, name),
    )


def _import_says(conn: sqlite3.Connection, sid: str) -> tuple[str, str]:
    """What the import read and what it did not (core/ingest/coverage.py), as (in view, folded).
    A clean import's headline folds with the file's details; one that says the format is
    unverified, that rows or parts were not imported or that items wait for review stays in view,
    with its items. Text from the report goes through q()."""
    c = import_coverage.summary(conn, sid)
    if c is None:
        return "", ""
    clean = (
        not c.attention
        and not c.format_unverified
        and c.headline.startswith("Imported all ")
        and not c.headline.startswith("Imported all 0 ")  # nothing read is worth saying
        and "not imported" not in c.headline
    )
    if clean:
        return "", e(c.headline)
    items = "".join(f"<li>{_note(i)}</li>" for i in c.attention)
    return f"<p><b>{e(c.headline)}</b></p>" + (f"<ul>{items}</ul>" if items else ""), ""


_NAMES = 12  # a longer run of names in an import's note folds


def _note(item: import_coverage.CoverageItem) -> str:
    """One thing an import left to review, in the words of core/ingest/coverage.py. A LEAPP report
    holds hundreds of tables Mabillon does not read, and one note names them all: a run that long
    folds under the words that lead into it, and what it means for a claim stays in view."""
    parts = item.parts
    lead = next((n for n, (said, name) in enumerate(parts) if not name and said[-2:] == ": "), None)
    if lead is None or sum(name for _said, name in parts[lead + 1 :]) <= _NAMES:
        return import_coverage.render(item, q, e)
    warning = import_coverage.render(replace(item, parts=parts[:lead]), q, e)
    names = import_coverage.render(replace(item, parts=parts[lead + 1 :], locators=()), q, e)
    title = e(parts[lead][0].strip().removesuffix(":"))
    return f"{warning}<details><summary>{title}</summary><p>{names}</p></details>"


def _records_note(conn: sqlite3.Connection, sid: str, records: int) -> str:
    """Why the number of records differs from the rows the import says it read: rows kept as
    accounts are not records, and one row can hold several (a contact's two numbers). Plain text,
    "" when they match."""
    row = conn.execute(
        "SELECT payload_json FROM source_coverage WHERE source_id = ?", (sid,)
    ).fetchone()
    try:
        tables = json.loads(row[0]).get("tables", []) if row else []
    except (ValueError, AttributeError):
        return ""
    imported = sum(int(t.get("rows_imported") or 0) for t in tables)
    if not imported or imported == records:
        return ""
    accounts = sum(int(t.get("rows_imported") or 0) for t in tables if t.get("kind") == "accounts")
    parts = []
    if accounts:
        parts.append(f"{accounts:,} account row{'s' if accounts != 1 else ''} kept as accounts")
    extra = records - (imported - accounts)
    if extra > 0:
        parts.append(
            f"{extra:,} more record{'s' if extra != 1 else ''} from rows that hold two or more "
            "(a contact's numbers)"
        )
    elif extra < 0:
        parts.append(f"{-extra:,} row{'s' if extra != -1 else ''} not stored as records")
    return "; ".join(parts)


def _remove(page: Page, conn: sqlite3.Connection, s: Setup, sid: str, name: str) -> str:
    """Taking a wrongly imported file out again: only before the first audit, and so not while it
    starts, either."""
    if s.locked or conn.execute("SELECT 1 FROM pipeline_runs LIMIT 1").fetchone() is not None:
        return ""
    act = (
        f"<p class='su-wait'>You can remove it when {e(s.wait)}.</p>"
        if s.job is not None
        else page.form(
            "/case/remove_file",
            f"<input type='hidden' name='source' value='{e(sid)}'>"
            f"<label class='vh' for='why-{e(sid)}'>Why {q(name)} is removed</label>"
            f"<input type='text' id='why-{e(sid)}' name='reason' required maxlength='500'"
            " placeholder='Why, in one sentence' autocomplete='off'>"
            f"<button type='submit'><span>Remove {q(name)}</span></button>",
            "su-pick",
            back=at(S.FILES),
            anchor="files",
        )
    )
    return (
        "<div class='su-gone'><h3>Remove a wrongly imported file</h3><p class='muted'>Only before "
        "the first audit. Mabillon's copy and its records go; your original file is not touched, "
        "and the audit log keeps the removal with the file's SHA-256. A backup made before the "
        f"removal still holds the file.</p>{act}</div>"
    )


# ---------------------------------------------------------------- adding a file


def _import(
    page: Page, s: Setup, kind: str, name: str, about: str, words: str, solid: bool, mark: str = ""
) -> str:
    """One row that takes a file, with what was wrong with the last one right under its field."""
    id = "report" if kind == "report" else "document"
    mark = mark or ("phone" if kind == "report" else "doc")
    if s.job is not None:
        return (
            f"<div class='su-in' id='{id}'>{icon(mark)}<div><h2>{name}</h2><p class='muted'>{about}"
            f"</p><p class='su-wait'>You can add a file when {e(s.wait)}.</p></div></div>"
        )
    bad = s.refused if s.refused is not None and s.refused.kind == kind else None
    wrong = f" aria-invalid='true' aria-describedby='why-{id}'" if bad else ""
    order = (
        "<details class='su-dates'><summary>Does this report write dates like 3/4?</summary>"
        + k.field(
            "date-order",
            "Date order",
            _select(
                "date_order",
                "<option value=''>let Mabillon work it out</option>"
                "<option value='mdy'>month first (3/4 is 4 March)</option>"
                "<option value='dmy'>day first (3/4 is 3 April)</option>",
                " id='date-order'",
            ),
        )
        + "</details>"
        if kind == "report"
        else ""
    )
    return (
        "<form method='post' action='/case/import' enctype='multipart/form-data' class='su-in'"
        + f" id='{id}'>"
        + NO_ENTER
        + f"<input type='hidden' name='token' value='{e(page.token)}'>"
        + page.case_field()
        + f"<input type='hidden' name='kind' value='{e(kind)}'>"
        f"{icon(mark)}<div><h2><label for='f-{id}'>{name}</label></h2><p class='muted'>{about}</p>"
        f"<div class='su-pick{' su-bad' if bad else ''}'><input type='file' id='f-{id}' name='file'"
        f" accept='{_ACCEPT[kind]}' required{wrong}>"
        f"<button type='submit'{" class='primary'" if solid else ''}>{words}</button>"
        + (_why(bad, id) if bad else "")
        + f"</div>{order}</div></form>"
    )


def _why(bad: Refused, id: str) -> str:
    """What was wrong with the file, and what to do about it."""
    why = e(bad.why)
    said = f"{q(bad.file)} was not added to the case."
    if bad.unread:
        said = f"Mabillon cannot open {q(bad.file)}. Nothing was added to the case."
        be = _SHOULD_BE.get(PurePath(bad.file).suffix.lower(), "a file of that kind")
        why = f"It is not {be}, or it is damaged or locked with a password. " + (
            "Choose the phone's own report, or export it again without a password."
            if bad.kind == "report"
            else "Choose the document itself, or save it again without a password."
        )
    return (
        f"<div class='su-why' id='why-{id}'>{k.refused(said)}" + (f"<p>{why}</p>" if why else "")
        + "</div>"
    )  # fmt: skip


def _another_document(page: Page, s: Setup) -> str:
    """A case can hold more than one government document; most hold one, so this folds."""
    bad = s.refused is not None and s.refused.kind == "govdoc"
    return (
        f"<details class='su-more'{' open' if bad else ''}><summary>Add another government "
        "document</summary>"
        + _import(
            page,
            s,
            "govdoc",
            "Another government document",
            "A second document to check, as a PDF.",
            "Import the document",
            False,
        )
        + "</details>"
    )


def _more_files(page: Page, s: Setup, document: bool = True) -> str:
    return (
        "<div class='su-another'>"
        + _import(
            page,
            s,
            "report",
            "Another phone, or another report?",
            _REPORTS,
            "Import the report",
            False,
            "plus",
        )
        + "</div>"
        + (_another_document(page, s) if document else "")
    )


def _copies(s: Setup) -> str:
    return (
        "<details class='su-more'><summary>Where the copies are kept</summary><p>Read-only copies "
        f"in <span class='mono'>{typed(s.inputs)}</span>. Your original files are not changed.</p>"
        "</details>"
    )

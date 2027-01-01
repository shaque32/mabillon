"""Untrue lines the citation tracer once passed (the bug hunt of 2026-12-30): each state that makes
the product say one is built here, and the tracer must name the line itself.

It passed them because it worked the line out by the product's own rule. Where the product no
longer prints a line, its test puts it where the page has the words printed there now; what the
tracer works out is held as well, whatever the pages say.
"""

from __future__ import annotations

import html
import json
import re
import shutil
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from core import pipeline
from core.contracts import ClaimType, DocKind, EvidenceStatus, ExcerptSplit, Stance, Verdict
from core.db import apply_schema, connect
from core.ingest.govdoc import PdfGovDocIngester
from core.ingest.ufdr import UfdrImporter
from core.restore.store import add_exhibit
from core.review import actions
from core.review.redecide import redecide
from core.review.status import claim_states
from eval import run_pipeline
from eval.fidelity import trace_citations as tc
from eval.fidelity.doc_times import sentences, times_in
from eval.fidelity.read_words import PageReader
from eval.pipeline_fakes import fake_components
from eval.synthetic import govdocs
from eval.synthetic import ufdr as G
from eval.synthetic.govdocs import Para
from ui.app import App, Request

ME = "expert:Dana Reyes"
NY = "America/New_York"
ZONES = {"item1": NY, "item2": NY}
Change = Callable[[sqlite3.Connection], object]


def _page(db: Path, name: str) -> str:
    app = App(str(db), expert="Dana Reyes", port=8765, model_check=None)
    path, query = {
        "home": ("/", {}),
        "report": ("/report/read", {}),
        "front": ("/report", {}),
    }.get(name, (f"/{name}", {}))
    if name.startswith("C"):
        path, query = "/claim", {"id": name}
    return app.handle(Request("GET", path, query, {"host": "127.0.0.1:8765"})).text


def _reader(db: Path, zones: dict[str, str] = ZONES) -> PageReader:
    r = tc.page_reader(db, zones)
    assert r is not None
    return r


def _words(page: str) -> str:
    page = re.sub(r"<(svg|style)\b.*?</\1>", "", page, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def _named(db: Path, name: str, now: str, line: str, zones: dict[str, str] = ZONES) -> None:
    """The untrue line is in what the tracer says is wrong with the page. Where the product no
    longer prints it, it is put in place of `now`, the words the page has there today."""
    page, untrue = _page(db, name), _words(line)
    if untrue not in _words(page):
        assert now in page, f"the page has neither {untrue!r} nor {now!r}"
        page = page.replace(now, line, 1)
        assert untrue in _words(page)
    r = _reader(db, zones)
    claim = name if name.startswith("C") else None
    found = r.read("claim" if claim else name, f"{name}.html", page, claim)
    assert [f for f in found if untrue in f.shown and untrue not in f.should]


@pytest.fixture(scope="module")
def audited(tmp_path_factory) -> Path:
    db = tmp_path_factory.mktemp("untrue") / "case01.db"
    run_pipeline.build_case("case01", db).close()
    c = connect(db)
    pipeline.run_audit(c, fake_components(accept=False))
    c.commit()
    c.close()
    return db


@pytest.fixture
def changed(audited, tmp_path) -> Callable[[Change], Path]:
    def make(change: Change) -> Path:
        db = tmp_path / "case01.db"
        shutil.copy(audited, db)
        c = connect(db)
        change(c)
        c.commit()
        c.close()
        return db

    return make


# ---- what an examiner did after the audit

NOT_READ = (
    "The audit in this report ran before this was said, so it used only what had been said by then."
)


def test_a_phone_named_after_the_audit_was_not_audited_that_way(changed):
    db = changed(lambda c: actions.name_device(c, "dev:item1", ["TARGET PHONE"], ME))
    line = "Every claim that names the phone this way was audited on that device."
    _named(db, "report", NOT_READ, line)


def test_a_zone_given_after_the_audit_read_nothing(changed):
    def give(c: sqlite3.Connection) -> None:
        c.execute("UPDATE devices SET timezone = NULL WHERE id = 'dev:item2'")
        actions.set_device_zone(c, "dev:item2", "America/Chicago", ME)

    line = "Every time range on this phone was read in that zone."
    _named(changed(give), "report", NOT_READ, line)


def test_a_withdrawn_stipulation_was_recorded(changed):
    def withdraw(c: sqlite3.Connection) -> None:
        for (s,) in c.execute("SELECT id FROM stipulations").fetchall():
            actions.withdraw_stipulation(c, s, ME)

    now, line = (f"No device-ownership stipulation {x}." for x in ("stands", "was recorded"))
    _named(changed(withdraw), "report", now, line)


def test_verdicts_run_again_later_are_no_new_audit(changed):
    day = datetime.now(UTC) + timedelta(days=3)
    db = changed(lambda c: redecide(c, ME, lambda: day))
    now = re.search(r"Audited [A-Z][a-z]{2} \d+, \d{4}", _page(db, "home"))
    assert now is not None
    _named(db, "home", now[0], f"Audited {day:%b} {day.day}, {day.year}")


def test_confirming_an_override_keeps_it_an_override_with_its_note(changed):
    def sign(c: sqlite3.Connection) -> None:
        actions.override_verdict(c, "C06", Verdict.CONTRADICTED, ME, "My own reading.")
        actions.confirm_verdict(c, "C06", ME, "")

    db = changed(sign)
    (own,) = _reader(db).words.history.signed.values()
    assert (own.how, own.note) == ("overridden", "My own reading.")
    # the confirmation is a line of its own, under the override and its note
    for name in ("report", "C06"):
        page = _page(db, name)
        said = re.search(
            r"Verdict overridden by .*?Note: .*?Verdict confirmed by [^<]*", page, re.S
        )
        assert said is not None
        r, claim = _reader(db), name if name.startswith("C") else None
        kind = "claim" if claim else name
        there = r.read(kind, f"{name}.html", page, claim)
        assert not [f for f in there if "confirmed by Dana Reyes" in f.shown + f.should]
        left = page.replace("Verdict confirmed by Dana Reyes", "Verdict confirmed by Dana Webb")
        assert [f for f in r.read(kind, f"{name}.html", left, claim) if "Dana Webb" in f.shown]


def test_a_link_stays_with_the_person_it_was_confirmed_for(changed):
    def pass_on(c: sqlite3.Connection) -> None:
        used = {a for (a,) in c.execute("SELECT account_id FROM identity_links")}
        free = next(
            a
            for (a,) in c.execute("SELECT id FROM accounts WHERE id LIKE '%item2%' ORDER BY id")
            if a not in used
        )
        actions.link_account(c, free, "person:dev:item1:owner", ME, "His second number")
        actions.stipulate_device_owner(c, "dev:item1", "Marcus Webb", ME)

    now, line = (f'is used by <span class="q">{x}</span>' for x in ("Daniel Petrov", "Marcus Webb"))
    _named(changed(pass_on), "report", now, line)


def test_anothers_decision_is_not_yours(changed):
    def decide(c: sqlite3.Connection) -> None:
        one = next(x for s in claim_states(c) for x in s.evidence if x.stance is Stance.SUPPORTS)
        ann = "expert:Ann Lee"
        actions.decide_evidence(c, one.id, EvidenceStatus.ACCEPTED, ann, "Read it.")

    _named(changed(decide), "front", "1 decision was made after", "You made 1 decision after")


# ---- which reviewer it was


@pytest.mark.parametrize("cloud", [True, False])
def test_the_ai_reviewer_of_a_cloud_case_is_not_local(audited, tmp_path, cloud):
    db = tmp_path / "case01.db"
    shutil.copy(audited, db)
    if cloud:
        c = sqlite3.connect(db)
        c.execute("UPDATE model_runs SET model_sha256 = 'api:made-up'")
        c.commit()
        c.close()
        _named(db, "report", "by the AI reviewer", "by the local AI reviewer")
        return
    r = _reader(db)
    page = _page(db, "report")
    said = [f for f in r.read("report", "report.html", page, None) if "ai_reviewed" in f.should]
    assert not said


# ---- counts of messages and records


def _twice(c: sqlite3.Connection) -> str:
    rows = c.execute(
        "SELECT body FROM messages WHERE body IS NOT NULL GROUP BY body HAVING count(*) = 1"
    )
    good = [b for (b,) in rows if re.fullmatch(r"[A-Za-z][A-Za-z ,']{25,80}[.?]?", b)]
    return f"{good[0]}\n{good[1]}\n{good[0]}"


def test_two_lines_of_an_exhibit_can_be_one_message(changed):
    db = changed(lambda c: add_exhibit(c, "GX", _twice(c), ExcerptSplit.LINE, ME))
    r = _reader(db)
    page = _page(db, "report")
    said = "Quoted messages 1 and 3 were found in one and the same message in the phone records."
    assert page.count(said) == 2  # beside the count, and in the Selection audit
    for shown in (
        page,
        page.replace(f" {said}", ""),
        page.replace("messages 1 and 3 were", "messages 1 and 2 were"),
    ):
        found = [
            f for f in r.read("report", "report.html", shown, None) if "3 of 3 quoted" in f.shown
        ]
        assert len(found) == (shown != page) * 2


def test_one_record_read_for_two_parts_of_a_claim_is_one_record(changed):
    def again(c: sqlite3.Connection) -> None:
        c.row_factory = sqlite3.Row
        part = c.execute("SELECT * FROM assumptions WHERE claim_id = 'C05'").fetchone()
        row = {**dict(part), "id": part["id"] + "x"}
        marks = ", ".join("?" * len(row))
        c.execute(f"INSERT INTO assumptions VALUES ({marks})", tuple(row.values()))
        for e in c.execute(
            "SELECT * FROM evidence_items WHERE assumption_id = ? AND stance = 'supports'",
            (part["id"],),
        ).fetchall():
            e = {**dict(e), "id": e["id"] + "x", "assumption_id": row["id"]}
            marks = ", ".join("?" * len(e))
            c.execute(f"INSERT INTO evidence_items VALUES ({marks})", tuple(e.values()))
        # what the audit's own entry says it stored for the claim
        c.execute("DROP TRIGGER audit_log_no_update")
        seq, p = c.execute(
            "SELECT seq, payload_json FROM audit_log WHERE action = 'pipeline.claim'"
            " AND json_extract(payload_json, '$.claim_id') = 'C05' ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        d = json.loads(p)
        d["manifest"]["assumptions"].append(row["id"])
        d["manifest"]["evidence"] += [
            i
            for (i,) in c.execute(
                "SELECT id FROM evidence_items WHERE assumption_id = ?", (row["id"],)
            )
        ]
        c.execute("UPDATE audit_log SET payload_json = ? WHERE seq = ?", (json.dumps(d), seq))

    db = changed(again)
    r = _reader(db)
    c = r.words.claims["C05"]
    assert (r.states.support(c), r.states.records(c)) == (2, 1)
    asks = [x for _, x in r.states.needs(c) if "it reads as support" in x]
    assert asks and asks[0].startswith("Mabillon found 1 record it reads as support")
    counts = tc.PageCounts(db, ZONES)
    for n in (1, 2):
        found = tc.Report()
        said = f"Mabillon found {n} record{'s' * (n > 1)} it reads as support."
        counts.check("claim_C05.html", f"<main><p>{said}</p></main>", found)
        assert (said[:-1] in [x.shown for x in found.findings]) == (n == 2)
    counts.close()


def test_two_files_of_one_name_are_told_apart(changed):
    """A page that cites a row of "Report.xlsx" does not say of which phone."""

    def same(c: sqlite3.Connection) -> None:
        c.execute("UPDATE sources SET file_name = 'Report.xlsx' WHERE id IN ('item1', 'item2')")

    db = changed(same)
    page = _page(db, "report")
    said = [f for f in _reader(db).read("report", "report.html", page) if f.shown == "Report.xlsx"]
    assert [f.should for f in said] == ["one of 2 files so called"]


# ---- odd dates


def test_a_date_no_phone_was_used_on_is_in_no_pace(changed):
    def unset(c: sqlite3.Connection) -> None:
        one = "SELECT id FROM messages WHERE ts_utc IS NOT NULL ORDER BY ts_utc DESC LIMIT 1"
        c.execute(f"UPDATE messages SET ts_utc = '1970-01-01T00:00:05Z' WHERE id = ({one})")

    db = changed(unset)
    counts = _reader(db).quotes.counts
    assert not [r for r in counts.recs.values() if r.at and r.at.year < 1990]
    assert all(s.start.year > 1990 for s in counts.stretches())


# ---- a small phone of its own

A, B = ("+12025550111", "Me", True), ("+12025550122", "Reyes", False)
QUOTE = "bring the blue folder to the office"


def _at(local: str, fold: int = 0) -> datetime:
    return datetime.fromisoformat(local).replace(tzinfo=ZoneInfo(NY), fold=fold).astimezone(UTC)


def _phone(
    tmp: Path,
    said: str,
    texts: list[tuple[str, datetime | None]],
    *,
    name: str | None = None,
    contacts: tuple[tuple[str, str], ...] = (),
    answer: str | None = None,
) -> tuple[Path, PageReader]:
    """An audited case of one phone with these messages and a document that says this. name: the
    conversation's own title; without one, the import lists who is in it."""
    texts_ = [
        G.model(
            "InstantMessage",
            G.field("Source", "Signal"),
            G.one("From", G.party(*A, role="From")),
            G.many("To", [G.party(*B, role="To")]),
            G.field("Body", body),
            *([G.ts_field("TimeStamp", G.iso_local(t, 0))] if t else []),
            id=f"m{i}",
        )
        for i, (body, t) in enumerate(texts)
    ]
    chat = G.model(
        "Chat",
        G.field("Source", "Signal"),
        G.field("Id", "c1"),
        G.field("Name", name),
        G.many("Participants", [G.party(*A), G.party(*B)]),
        G.many("Messages", texts_, "InstantMessage"),
        id="chat-1",
    )
    saved = [
        G.model(
            "Contact",
            G.field("Source", "Phone"),
            G.field("Name", who),
            G.many(
                "Entries",
                [
                    G.model(
                        "PhoneNumber",
                        G.field("Category", "Mobile"),
                        G.field("Value", number),
                        id=f"n{i}",
                    )
                ],
            ),
            id=f"k{i}",
        )
        for i, (who, number) in enumerate(contacts)
    ]
    meta = [
        ("DeviceInfoSelectedDeviceName", "Phone"),
        ("DeviceInfoTimeZone", "(UTC-05:00)  New_York  (America)"),
    ]
    db = tmp / "small.db"
    c = connect(db)
    apply_schema(c)
    pack = G.write_package(tmp / "p1.ufdr", G.report_xml({"Chat": [chat], "Contact": saved}, meta))
    UfdrImporter(source_id="p1").import_source(pack, c)
    paras = (Para(govdocs.AFFIDAVIT_TITLE, heading=True), Para(said, 1))
    pdf = tmp / "doc.pdf"
    govdocs._write(govdocs._layout(paras, indent_style=False), pdf, "affidavit")
    _, read = PdfGovDocIngester(DocKind.AFFIDAVIT).ingest(pdf, c)
    para = next(p for p in read if said[:20] in p.text)
    actions.add_claim(c, "C01", para.id, said, ClaimType.COMMUNICATION, ME)
    if answer:
        actions.answer_zone_question(c, "dev:p1", answer, ME)
    pipeline.run_audit(c, fake_components(accept=False))
    c.commit()
    c.close()
    return db, _reader(db, {"p1": NY})


def _row(r: PageReader):
    (row,) = r.timeline.rows
    return row


def test_nobody_knows_what_was_sent_around_a_message_with_no_time(tmp_path):
    other = "a word about something else entirely"
    texts = [(other, _at("2026-01-01T10:00")), (QUOTE, None), (other + " again", None)]
    db, r = _phone(tmp_path, f'On January 1, 2026, Me wrote "{QUOTE}".', texts)
    assert r.quotes.no_time()[1].startswith("1 quoted message has no time")
    now = "1 quoted message has no time, so what was sent around it is not known."
    line = "No message found around the document's quotes is left out."
    _named(db, "home", now, line, {"p1": NY})
    # alone in its conversation, there is nothing to leave out
    (tmp_path / "b").mkdir()
    _, r = _phone(tmp_path / "b", f'On January 1, 2026, Me wrote "{QUOTE}".', texts[1:2])
    assert r.quotes.no_time()[0]


def test_an_hour_that_ran_twice_is_two_times_and_one_that_was_skipped_is_none(tmp_path):
    said = f'On November 1, 2026, at 1:30 a.m., Me wrote "{QUOTE}".'
    for fold in (0, 1):
        (tmp_path / str(fold)).mkdir()
        texts = [(QUOTE, _at("2026-11-01T01:30:20", fold))]
        db, r = _phone(tmp_path / str(fold), said, texts)
        assert _row(r).status not in ("Time differs", "Record tied, time differs")
        assert all(x.near for t in _row(r).tied for x in t.shown)
    now = (
        "Not compared: the clocks in America/New_York were set back that day, so this time came"
        " twice and the document does not say which one it means."
    )
    line = "No record the sentence names is within 5 min of the stated time."
    _named(db, "timeline", now, line, {"p1": NY})
    (tmp_path / "s").mkdir()
    said = f'On March 8, 2026, at 2:30 a.m., Me wrote "{QUOTE}".'
    db, r = _phone(tmp_path / "s", said, [(QUOTE, _at("2026-03-08T03:30:20"))])
    assert not _row(r).tied
    assert _row(r).summary.endswith("were set forward that day and never showed this time.")
    now = (
        "Not compared: the clocks in America/New_York were set forward that day and never showed"
        " this time."
    )
    line = "Records the sentence names are at the stated time (within 5 min)."
    _named(db, "timeline", now, line, {"p1": NY})


def test_a_phone_that_was_elsewhere_is_not_compared_in_its_files_zone(tmp_path):
    said = f'On March 5, 2026, at 9:07 p.m., Me wrote "{QUOTE}".'
    texts = [(QUOTE, _at("2026-03-06T00:07:20"))]
    db, r = _phone(tmp_path, said, texts, answer="other")
    assert not any(x.off is not None for t in _row(r).tied for x in t.shown)
    note = " was that the phone was in another time zone than its file states"
    assert any(note in n for n in _row(r).notes)
    page = _page(db, "timeline")
    assert note in _words(page) and "after it" not in _words(page)
    (tmp_path / "k").mkdir()
    kept, r = _phone(tmp_path / "k", said, texts, answer="kept")
    assert any(x.off == 2 * 3600 + 59 * 60 + 20 for t in _row(r).tied for x in t.shown)
    # the page of a phone that kept its zone, shown for one that did not
    found = _reader(db, {"p1": NY}).read("timeline", "timeline.html", _page(kept, "timeline"), None)
    assert [f for f in found if "2 h 59 min after it" in f.shown]


def test_a_list_of_who_is_in_a_conversation_is_no_name_for_one_of_them(tmp_path):
    said = f'On March 5, 2026, Me wrote "{QUOTE}" to Reyes.'
    texts = [(QUOTE, _at("2026-03-05T21:07:20"))]

    def titles(r: PageReader) -> list[str]:
        return [x[0] for a in r.accounts.of.values() for x in a.raw if x[1] == "title"]

    _, r = _phone(tmp_path, said, texts)
    (made,) = [t for (t,) in r.facts.db.execute("SELECT title FROM threads")]
    assert made and "+12025550111" in made
    assert not titles(r)
    (tmp_path / "n").mkdir()
    _, r = _phone(tmp_path / "n", said, texts, name="Alex S")
    assert titles(r) == ["Alex S"]


def test_a_saved_contact_with_the_accounts_number_is_an_account_found(tmp_path):
    said = f'On March 5, 2026, Me wrote "{QUOTE}".'
    texts = [(QUOTE, _at("2026-03-05T21:07:20"))]
    saved = (("Alexander Sokolov", "(202) 555-0122"),)
    _, r = _phone(tmp_path, said, texts, contacts=saved)
    held = r.accounts.saved("ALEXANDER SOKOLOV")
    assert held and "+12025550122" in held
    assert r.accounts.saved("Marcus Webb") is None


# ---- times and sentences of the document


@pytest.mark.parametrize(
    ("said", "days"),
    [
        ("On March 17 and 18, 2026, he called.", ["2026-03-17", "2026-03-18"]),
        ("On March 17, 18 and 19, 2026, he called.", ["2026-03-17", "2026-03-18", "2026-03-19"]),
        ("On March 17/18, 2026, he called.", ["2026-03-17", "2026-03-18"]),
        ("On 17 March 2026 he called.", ["2026-03-17"]),
        ("On March 17, 2026, he called.", ["2026-03-17"]),
    ],
)
def test_every_day_the_document_writes_is_read(said, days):
    got: set[str] = set()
    for x in times_in("p", said, {2026}):
        d, last = x.start, x.end or x.start
        while d is not None and d <= last:
            got.add(f"{d:%Y-%m-%d}")
            d += timedelta(days=1)
            if x.end is not None and d >= last:
                break
    assert got == set(days)


@pytest.mark.parametrize(
    "said",
    [
        "See Ex. 4 at page 2 for the message he sent.",
        "Lt. Col. Vane sent it on March 5, 2026.",
        "He cites U.S. v. Marsh for the rule.",
        "It was sent at approx. 9 p.m. that day.",
    ],
)
def test_no_sentence_ends_at_a_short_form(said):
    assert sentences(said) == [(0, len(said))]
    two = said + " He left."
    assert len(sentences(two)) == 2


@pytest.mark.parametrize(
    "said",
    ["At 2:30 a.m. on Monday, March 8, 2026", "On Monday, March 17, 2026 and March 20, 2026"],
)
def test_a_wrong_weekday_is_a_difference_and_no_date_compared(changed, said):
    text = f'{said}, PETROV told REYES "got the money, come get it".'
    first = "(SELECT id FROM govdoc_paragraphs ORDER BY id LIMIT 1)"
    sql = f"UPDATE govdoc_paragraphs SET text = ? WHERE id = {first}"  # noqa: S608 - fixed text
    db = changed(lambda c: c.execute(sql, (text,)))
    r = _reader(db)
    row = next(x for x in r.timeline.rows if x.said.weekday_wrong)
    assert row.status == "Weekday differs" and row.notes[0].startswith("Not compared: ")

    def found(page: str) -> list[str]:
        read = r.read("timeline", "t.html", page, None)
        return [x.shown for x in read if re.search("Weekday|ompared", x.shown)]

    page = _page(db, "timeline")
    assert "Weekday differs" in page and not found(page)
    assert found(page.replace("Not compared: ", "Compared: "))
    report = _page(db, "report")
    line = re.search(r"(\d+) could be compared", report)
    assert line

    def counted(page: str) -> list[str]:
        return [
            x.shown
            for x in r.read("report", "r.html", page, None)
            if "could be compared" in x.shown
        ]

    assert not counted(report)
    assert counted(report.replace(line[0], f"{int(line[1]) + 1} could be compared"))

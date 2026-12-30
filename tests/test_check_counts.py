"""Counts a page states, counted again from the case's rows (eval/fidelity).

Invented records only. Each piece of page is tried with its true count, then with a wrong one.
"""

from __future__ import annotations

import random
import re
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from core.restore.match import Body, Index
from core.selection.audit import lookup_note
from core.selection.picks import look_up
from eval.fidelity import check_counts, plant_faults, trace_citations
from eval.fidelity.page_sentences import SENTENCES

ZONES = {"p": "America/New_York"}


@pytest.fixture
def pages(tmp_path: Path):
    path = tmp_path / "case.db"
    c = sqlite3.connect(path)
    c.executescript(
        """
        CREATE TABLE sources (id TEXT, file_name TEXT, kind TEXT, imported_at_utc TEXT);
        CREATE TABLE devices (id TEXT, source_id TEXT);
        CREATE TABLE accounts (id TEXT, device_id TEXT, app TEXT, identifier TEXT,
            display_name TEXT);
        CREATE TABLE identity_links (account_id TEXT, person_id TEXT, status TEXT);
        CREATE TABLE threads (id TEXT, app TEXT, title TEXT);
        CREATE TABLE messages (id TEXT, source_id TEXT, thread_id TEXT, locator TEXT, ts_utc TEXT,
            body TEXT, sender_account_id TEXT, sender_raw TEXT, direction TEXT);
        CREATE TABLE message_recipients (message_id TEXT, account_id TEXT);
        CREATE TABLE calls (id TEXT, source_id TEXT, app TEXT, locator TEXT, ts_utc TEXT,
            from_account_id TEXT, to_account_id TEXT);
        CREATE TABLE contacts (id TEXT, source_id TEXT);
        CREATE TABLE claims (id TEXT, status TEXT);
        CREATE TABLE assumptions (id TEXT, claim_id TEXT, kind TEXT, is_core INTEGER, text TEXT,
            template_id TEXT, params_json TEXT);
        CREATE TABLE verdicts (id TEXT, claim_id TEXT, pipeline_run_id TEXT, decided_at_utc TEXT,
            verdict TEXT, supported_basis TEXT, override_note TEXT, reasons_json TEXT);
        CREATE TABLE evidence_items (id TEXT, record_id TEXT, assumption_id TEXT, stance TEXT,
            rationale TEXT);
        CREATE TABLE evidence_reviews (evidence_id TEXT, seq INTEGER, reviewer_kind TEXT,
            status TEXT);
        CREATE TABLE check_results (id TEXT, assumption_id TEXT, check_name TEXT,
            outcome TEXT, searched TEXT, detail TEXT, record_ids_json TEXT);
        CREATE TABLE source_coverage (source_id TEXT, payload_json TEXT);
        CREATE TABLE pipeline_runs (id TEXT, status TEXT);
        CREATE TABLE audit_log (seq INTEGER, at_utc TEXT, actor TEXT, action TEXT,
            payload_json TEXT);

        INSERT INTO sources VALUES ('p', 'phone.zip', 'leapp', '2026-01-01T00:00:00Z');
        INSERT INTO threads VALUES ('t', 'Signal', 'Bo');
        INSERT INTO messages (id, source_id, thread_id, locator, ts_utc, body, sender_account_id)
            VALUES
            ('msg:p:1', 'p', 't', 'm/1', '2024-01-15T19:10:00Z', 'Bring the red bag', 'a1'),
            ('msg:p:2', 'p', 't', 'm/2', '2024-01-15T19:12:00Z', 'ok', 'a2'),
            ('msg:p:3', 'p', 't', 'm/3', '2024-01-15T19:15:00Z', 'Bring the red bag', 'a1');
        INSERT INTO claims VALUES ('C01', 'accepted'), ('C02', 'accepted'), ('C03', 'proposed');
        INSERT INTO assumptions VALUES
            ('asm1', 'C01', 'event', 1, 'It was sent',
             'record_content', '{"count_op": "eq", "expected_count": 3, "channels": ["Signal"]}'),
            ('asm2', 'C01', 'time', 1, 'It was sent then', 'record_time', '{}');
        INSERT INTO verdicts VALUES
            ('v1', 'C01', 'r1', '2024-02-01T00:00:00Z', 'unproven', NULL, NULL, '[]'),
            ('v2', 'C02', 'r1', '2024-02-01T00:00:00Z', 'unproven', NULL, NULL, '[]');
        INSERT INTO evidence_items VALUES
            ('ev1', 'msg:p:1', 'asm1', 'supports', ''),
            ('ev2', 'msg:p:3', 'asm1', 'supports', ''),
            ('ev3', 'msg:p:2', 'asm2', 'complicates', ''),
            ('ev4', 'msg:p:2', 'asm2', 'irrelevant', '');
        INSERT INTO check_results VALUES
            ('chk1', 'asm2', 'absence', 'fail', '', '', '["msg:p:1", "msg:p:2", "msg:p:3"]');
        INSERT INTO pipeline_runs VALUES ('r1', 'complete');
        INSERT INTO source_coverage VALUES ('p', '{"counts": {"messages": 3,
            "calls_with_no_party": 6}, "format_support": "unverified", "tables":
            [{"name": "sms", "rows_read": 4, "rows_imported": 3}]}');
        INSERT INTO audit_log VALUES
            (1, '2024-02-01T00:00:00Z', 'expert:x', 'claim.accept', '{}'),
            (2, '2024-02-01T00:00:01Z', 'mabillon', 'pipeline.claim', '{"not_tested": null,
                "stored_items": 4, "dropped_labels": 9, "reviewer_failures": 0}');
        CREATE TABLE model_runs (params_json TEXT);
        INSERT INTO model_runs VALUES ('{"code_version": "26"}');
        INSERT INTO identity_links VALUES ('a1', 'person:x', 'confirmed');
        """
    )
    c.commit()
    c.close()
    got = trace_citations.PageCounts(path, ZONES)
    yield got
    got.close()


def _kinds(pages, name: str, text: str) -> set[str]:
    rep = trace_citations.Report()
    pages.check(name, f"<html><body><main>{text}</main></body></html>", rep)
    return {f.kind for f in rep.findings}


QUIET = (
    "<ul><li>The phone records hold 3 messages in that window, so this does not hold: No contact."
    " Records: <a title='msg:p:1'>message on PHONE</a>; and 2 more.</li></ul>"
)
NOTES = (
    "<li>Mabillon did not read all of phone.zip: Unverified format. Imported 3 rows of 4 rows read"
    " from 1 table. 2 items to review. Records in the parts<ul><li>Calls that name no party at all"
    " (no caller or callee), so no check ties them to anyone: 6.</li></ul></li>"
)
LETTER = "<pre class='letter'>\n1. The extraction\n2. The summary\nReports produced so far:\n</pre>"
TRUTHS = (
    "<section class='truths'><span class='tally'><span>Records found 1</span>"
    "<span>Not established 1</span></span></div>"
    "<span class='own p1'></span><span class='said'>Records found (derived)</span>"
    "<span class='b-todo'>2 to review</span><div class='meta'>Event or role · core</div>"
    "<label class='pick a'></label><label class='pick b'></label>"
    "<span class='own p2'></span><span class='said'>Not established</span>"
    "<span class='b-todo'>1 to review</span><div class='meta'>Time · core</div>"
    "<label class='pick c'></label></section>"
)


@pytest.mark.parametrize(
    ("page", "true", "false"),
    [
        ("claim_C01.html", "<p>Mabillon found 2 records it reads as support.</p>", "3 records"),
        ("claim_C01.html", "<p>1 contradicting or complicating item to review</p>", "2 contra"),
        ("claim_C01.html", "<p>1 retrieved records were labeled irrelevant</p>", "0 retr"),
        ("claim_C01.html", "<p>Bo holds exactly 3 messages between them</p>", "exactly 4"),
        ("claim_C01.html", "<nav><span class='pos'>C01 of 2</span></nav>", "of 3"),
        ("claim_C01.html", QUIET, "hold 4"),
        ("claim_C01.html", QUIET, "and 3 more"),
        ("claim_C01.html", TRUTHS, "Records found 2"),
        ("claim_C01.html", TRUTHS, "3 to review"),
        ("claims.html", "<a>1 claim needs you</a>", None),
        ("claims.html", "<a>2 claims need you</a>", "3 claims"),
        ("report.html", "<table class='summary'><tr><td>Support found: do you agree?</td>"
         "<td>1</td></tr><tr><td>Unproven, not tested</td><td>1</td></tr></table>", "<td>2</td>"),
        ("report.html", "<div>Mabillon did not read all of phone.zip: Imported 3 rows of 4 rows"
         " read from 1 table</div>", "of 5 rows"),
        ("report.html", NOTES, "2 rows of"),
        ("report.html", NOTES, "3 items to"),
        ("report.html", NOTES, "anyone: 5."),
        ("report.html", LETTER, "3. The summary"),
        ("report.html", "<p>4 evidence items stored; 9 labels discarded; 0 reviewer failures "
         "counted</p>", "8 labels"),
        ("report.html", "<h3>Model runs</h3><table><td class='mono'>{&quot;code_version&quot;:"
         "&quot;26&quot;}</td></table>", "&quot;27&quot;"),
        ("report.html", "<p>2 entries from 2024-02-01T00:00:00Z to 2024-02-01T00:00:01Z. Hash "
         "chain verified.</p>", "to 2023-02"),
        ("claims.html", "<section class='group' id='x'><h2><span>Unproven</span></h2>"
         "<span class='count'>2</span><span class='c'>Show 2 claims</span></section>",
         "Show 1"),
        ("claim_C01.html", "<p>1 of 1 files come from an untested export format</p>", None),
        ("claim_C01.html", "<li>Rule 3d: x holds eq 3 messages between a and b</li>", "eq 4"),
        ("log.html", "<table><tr><td>2</td><td>2024-02-01T00:00:01Z</td></tr></table>",
         "<td>1</td>"),
    ],
)  # fmt: skip
def test_a_count_is_read_against_the_rows_it_stands_for(pages, page, true, false):
    if false is None:  # a wrong count as it stands
        assert _kinds(pages, page, true) == {trace_citations.FALSE_COUNT}
        return
    assert not _kinds(pages, page, true)
    shape = re.escape(false).replace(re.escape(re.search(r"\d+", false)[0]), r"\d+", 1)
    wrong = re.sub(shape, false, true, count=1)
    assert wrong != true
    assert trace_citations.FALSE_COUNT in _kinds(pages, page, wrong)


@pytest.mark.parametrize(
    "text",
    [
        "<p>The case holds 7 strange messages.</p>",
        "<h2>Odd things (4)</h2>",
        "<p>Oddities 4</p>",
    ],
)
def test_a_count_in_words_no_check_reads_fails(pages, text):
    assert _kinds(pages, "report.html", text) == {trace_citations.UNREAD_COUNT}


@pytest.mark.parametrize(
    "text",
    [
        "<p><span class='q'>I sent 7 messages</span></p>",  # the source's own words
        "<p>At page 3, paragraph 12, on January 5, 2024 at 9:41 AM.</p>",
        "<p>Rule 3 applies.</p>",
    ],
)
def test_a_number_that_counts_nothing_is_passed_over(pages, text):
    assert not _kinds(pages, "report.html", text)


def test_records_of_one_name_are_numbered_from_one(pages):
    def links(a: int, b: int) -> str:
        return "".join(
            f"<a href='/x' title='msg:p:{i}'>message on <span class=\"q\">P</span> ({n})</a>; "
            for i, n in ((1, a), (2, b))
        )

    assert not _kinds(pages, "claim_C01.html", links(1, 2))
    assert _kinds(pages, "claim_C01.html", links(1, 3)) == {trace_citations.FALSE_COUNT}
    assert _kinds(pages, "claim_C01.html", links(1, 1)) == {trace_citations.FALSE_COUNT}
    # one record under two numbers
    assert _kinds(pages, "claim_C01.html", links(1, 2) + links(1, 3)) == {
        trace_citations.FALSE_COUNT
    }


def test_a_false_count_or_an_unread_one_fails_the_run():
    kinds = {trace_citations.FALSE_COUNT, trace_citations.UNREAD_COUNT}
    assert kinds <= trace_citations.MISMATCH


def test_the_planter_changes_only_counts_mabillon_states():
    text = "<p title='4 calls'>Rule 3: <span class='q'>5 bags</span>, page 2 of 9:41</p>"
    assert plant_faults.page_count(text, random.Random(1)) is None  # noqa: S311
    new, what = plant_faults.page_count(text + "<p>1,204 rows</p>", random.Random(1))  # noqa: S311
    assert new == text + "<p>1,205 rows</p>"
    assert "1,204 -> 1,205" in what


def test_a_changed_count_is_planted_on_every_kind_of_page():
    assert set(plant_faults.COUNT_PAGES) <= set(plant_faults.PLANTERS)
    names = ["selection", "timeline", "gaps", "claim_C01", "home", "report"]
    for n in names:
        on = [k for k, rx in plant_faults.COUNT_PAGES.items() if re.fullmatch(rx, f"{n}.html")]
        assert len(on) == 1, n


def test_what_two_phones_each_hold_is_counted_by_text_and_time(pages):
    """A copy is the same words at about the same time: two blank messages half an hour apart are
    two messages (v5, Liz Dehner's conversation on both phones)."""
    c = pages.counts
    at = datetime(2024, 1, 15, 19, 0, tzinfo=UTC)
    here = [("", 7), ("ok then", 10), ("only here", 12)]
    there = [("", 37), ("ok then", 10)]

    def record(k: int, source: str, text: str, minute: int) -> check_counts.Rec:
        r = replace(c.messages[0], id=f"msg:{source}:x{k}", source=source, thread=f"t-{source}")
        r = replace(r, at=at + timedelta(minutes=minute))
        c.flat[r.id] = text
        return r

    ours = [record(k, "p", *m) for k, m in enumerate(here)]
    theirs = sorted((record(k, "q", *m) for k, m in enumerate(there)), key=lambda r: r.at)
    c.file["q"] = "two.zip"
    c.messages = [*c.messages, *ours, *theirs]
    c.threads["t-p"], c.threads["t-q"] = ours, theirs
    said = (
        "The quoted messages are also on two.zip , but this exchange is not the same there: it"
        " holds {} messages that the exchange there does not, and lacks {} that it holds."
    )
    for numbers, wrong in (((2, 1), 0), ((1, 0), 1), ((3, 1), 1), ((2, 2), 1)):
        c.bad.clear()
        c.elsewhere("selection.html", said.format(*numbers), [ours[1]], ours)
        assert len(c.bad) == wrong


@pytest.mark.parametrize(
    "said",
    [
        "6 are not at the stated time: the record the sentence names is more than 5 min from it.",
        "1 names a record beside a negation Mabillon does not read; it says how far it is.",
        "2 name a record beside other words about time Mabillon does not read.",
        "2 name a weekday the calendar does not agree with.",
        "35 are at the stated time, and 57 name no record Mabillon can tie to it.",
    ],
)
def test_the_counts_of_the_timelines_summary_have_a_reader(pages, said):
    assert not _kinds(pages, "report.html", f"<p>{said}</p>")


def _say(pages, i: int, body: str) -> None:
    counts, key = pages.counts, f"msg:p:{i}"
    counts.recs[key] = replace(counts.recs[key], text=body)
    counts.runs[key] = [f" {' '.join(check_counts.words(body))} "]


@pytest.mark.parametrize(
    ("quote", "body", "how"),
    [
        ("bring $500 to the lot", "Bring  $500 to the lot!", 0),
        ("bring $500 to the lot.", "bring $500 to the lot", 0),
        ("bring $500, to the lot", "bring $500 to the lot", 1),
        ("call 555-1234, now", "call 555 1234 now", 1),
        ("half, so ½ kilo", "half so 1/2 kilo", 1),
        ("he paid 500 €, all of it", "he paid 500€ all of it", 1),
        ("bring $500 to the lot", "bring €500 to the lot", 2),
        ("sure thing, boss 👎", "sure thing boss 👍", 2),
        ("got 2.5 kilos for him", "got 2, 5 kilos for him", 2),
        ("move it by -5, then stop", "move it by 5 then stop", 2),
        ("ok see you there :)", "ok see you there :(", 2),
        ("take 50%, not more", "take 50 not more", 2),
    ],
)
def test_another_symbol_or_number_is_no_other_punctuation(pages, quote, body, how):
    """#389: as written, with other punctuation, with other symbols or numbers."""
    _say(pages, 2, body)
    want = [set(), set(), set()]
    want[how] = {"msg:p:2"}
    held = pages.counts.quoted(quote)
    assert [held.whole, held.loose, held.near] == want


def test_each_way_a_quote_is_held_is_counted_apart(pages):
    for i, body in enumerate(("bring $5 now", "bring €5 now", "bring $5, now"), 1):
        _say(pages, i, body)
    note = (
        "Found in 1 message, and the same words with different punctuation in 1 more message and"
        " with other symbols or numbers in 1 more message. Code does not decide which one is"
        " meant. Not placed."
    )
    line = "<li><span class='piece'><span class=\"q\">bring $5 now</span></span> {}</li>"
    pages.counts.looked_up("report.html", line.format(note))
    assert not pages.counts.bad
    swapped = note.replace("different punctuation in 1", "different punctuation in 2").replace(
        "numbers in 1", "numbers in 0"
    )
    pages.counts.looked_up("report.html", line.format(swapped))
    assert len(pages.counts.bad) == 2


@pytest.mark.parametrize(
    ("bodies", "said"),
    [
        (("$500 to the lot",), "are in 1 message, so"),
        (("$500 to the lot", "€500 to the lot"), "are in 2 messages, so"),
        (("500 to the lot", "$500 to the lot"), "were found, in 1 message, so"),
        (("Petrov 500, to the lot", "500 to the lot"), "different punctuation are in 1 more"),
    ],
)
def test_the_words_after_a_label_with_another_number_are_counted(pages, bodies, said):
    """The report's note on a document's quote, as the app writes it, and with each count of it
    changed."""
    quote = "Petrov: 500 to the lot"
    for i, body in enumerate(bodies, 1):
        _say(pages, i, body)
    index = Index([Body(f"m{i}", "p", str(i), x) for i, x in enumerate(bodies)])
    note = lookup_note(look_up(None, quote, 1, index, whole=True))  # type: ignore[arg-type]
    assert said in note
    assert any(pat.fullmatch(f"\u27e8note\u27e9 {note}") for _, _, pat, _ in SENTENCES)
    line = f"<li><span class='piece'><span class=\"q\">{quote}</span></span> {{}}</li>"
    pages.counts.looked_up("report.html", line.format(note))
    assert not pages.counts.bad
    for m in re.finditer(r"\d+", note):
        wrong = f"{note[: m.start()]}{int(m[0]) + 1}{note[m.end() :]}"
        pages.counts.bad.clear()
        pages.counts.looked_up("report.html", line.format(wrong))
        assert pages.counts.bad, wrong


@pytest.mark.parametrize("held", ["21 calls and 19 messages", "19 messages and 21 calls"])
def test_calls_and_messages_of_a_quiet_window_are_read_in_either_order(pages, held) -> None:
    """The larger number comes first. This case holds neither, so each is a wrong count."""
    line = QUIET.replace("3 messages", held)
    assert _kinds(pages, "claim_C01.html", line) == {trace_citations.FALSE_COUNT}

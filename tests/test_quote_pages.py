"""Quoted messages (/selection) and the messages around a quote (/selection/context), and what the
four plain pages that show a conversation share: how one is drawn (ui/talk.py), what else is near
it (ui/around.py) and how a quote's finding is said (ui/quotes.py). On synthetic case01; where a
test needs a situation case01 does not have, it edits its own copy. All data is synthetic.
"""

from __future__ import annotations

import html
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import pytest

from core.casework import cases
from core.casework.jobs import Job
from core.contracts import ExcerptSplit
from core.db import connect
from core.enrich.records import TEXTS_APART
from core.report.html import TWO_TEXTS
from core.report.selection import anchor, totals
from core.restore.store import add_exhibit
from core.selection.audit import EXCHANGE_GAP, selection_audit
from core.selection.picks import Lookup
from core.timeline.gaps import find_gaps
from core.timeline.records import CaseRecords
from core.timeline.settings import Settings
from eval import demo
from tests.test_selection import (  # noqa: F401
    EXPERT,
    HOST,
    NOW,
    M,
    _copy_message,
    _reword,
    _unit,
    built,
    conn,
    db,
)
from ui import around, overview_page, quotes, report_page, talk
from ui.app import App, Request

TELEGRAM = "thr:item1:Telegram:7"  # with @northstar, the messages paragraph 6 quotes
WHATSAPP = "thr:item1:WhatsApp:8"  # with Marc Garage
BAD = "<img src=x onerror=alert(1)>"  # a name or a text that must show as text
NEVER = "Not found does not show that a message was never sent."


def words(markup: str) -> str:
    """HTML as the reader sees it, on one line."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", markup)).split())


def shown(page: str) -> str:
    """The words of a page, without its styles and the bar."""
    return words(page.split("<div class='pl ", 1)[1])


def draw(db: Path, path: str, expert: str | None = "Test Expert", **query: str) -> str:  # noqa: F811
    page = App(db, expert=expert, port=8765).handle(Request("GET", path, query, dict(HOST)))
    assert page.status == 200, (path, query, page.status)
    return page.text


def finding(page: str) -> str:
    """The sentence on top of a page, and the note right under it."""
    top = re.search(r"<p class='pl-say'>(.*?)</p>(?:<p class='pl-note'>(.*?)</p>)?", page, re.S)
    return " ".join(words(said) for said in top.groups() if said)


@pytest.fixture(scope="module")
def audited(tmp_path_factory) -> Path:
    """The synthetic demo case: case01 with a finished audit, its labels scripted (no model)."""
    root = tmp_path_factory.mktemp("quotes")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    return case.db


def _from(conn: sqlite3.Connection, label: str) -> str:  # noqa: F811
    """The `from` of a link on a paragraph's quote."""
    return anchor(_unit(selection_audit(conn), f"¶{label}").id)


def paragraph(db: Path, conn: sqlite3.Connection, label: str, n: int) -> str:  # noqa: F811
    """The page of a paragraph's quotes, opened at message n."""
    return draw(db, "/selection/context", id=M(n), **{"from": _from(conn, label)})


def record(page: str) -> str:
    """The words of a page's last fold."""
    return words(page.split("<summary>For the record</summary>", 1)[1])


def rows(page: str) -> list[list[str]]:
    """The messages of a page's conversation, folded ones too: time, sender, words, note."""
    card = page.split("<section class='pl-card'", 1)[1].split("</section>", 1)[0]
    each = re.findall(r"<tr(?: class='here' id='here')?>(<td.*?)</tr>", card, re.S)
    return [[words(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)] for row in each]


# ---------------------------------------------------------------- words and times


def test_numbers_and_dates_read_as_a_person_writes_them() -> None:
    assert [talk.number(n) for n in (0, 1, 2, 9, 10, 1954)] == [
        "no",
        "one",
        "two",
        "nine",
        "10",
        "1,954",
    ]
    noon = datetime(2026, 3, 2, 12, 5, tzinfo=UTC)
    assert (talk.clock(noon), talk.clock(noon.replace(hour=0))) == ("12:05 PM", "12:05 AM")
    # one day, a span, and the year where it is not the one in view
    assert talk.dates(noon, noon, 2026) == "March 2"
    assert talk.dates(noon, noon + timedelta(days=8), 2026) == "March 2 to March 10"
    assert talk.dates(noon, noon + timedelta(days=8), 2025) == "March 2 to March 10, 2026"
    assert talk.dates(noon.replace(year=2025), noon) == "March 2, 2025 to March 2, 2026"


def test_a_sentence_starts_with_a_capital_past_a_link_and_never_in_cited_words() -> None:
    assert talk.upper("paragraph 6") == "Paragraph 6"
    assert (
        talk.upper("<a href='/x'>paragraph 6</a> quotes") == "<a href='/x'>Paragraph 6</a> quotes"
    )
    assert talk.upper('<span class="q">item1.xlsx</span>') == '<span class="q">item1.xlsx</span>'


def test_long_words_for_a_heading_are_cut_at_a_word() -> None:
    assert talk.short("one  two\nthree") == '<span class="q">one two three</span>'
    cut = talk.short("word " * 40, 22)
    assert cut == '<span class="q">word word word word</span>…'
    assert talk.short("x" * 50, 10) == '<span class="q">' + "x" * 10 + "</span>…"


def test_a_browser_title_never_holds_a_word_mabillon_does_not_say() -> None:
    assert talk.browser_title("its  done", "One message") == "its done"
    assert talk.browser_title("i deleted it", "One message") == "One message"
    assert talk.browser_title("the leader said so", "One message") == "One message"
    assert len(talk.browser_title("a " * 200, "x")) <= 81


# ---------------------------------------------------------------- one conversation


def test_sent_close_together_is_the_exchange_the_report_counts_by(conn) -> None:  # noqa: F811
    files = talk.Files(conn)
    checked = 0
    for unit in selection_audit(conn).units:
        for p in unit.passages:
            for rid in p.picked_ids:
                convo = files.talk(rid)
                a, b = convo.together(convo.pos[rid])
                assert tuple(convo.ids[a : b + 1]) == p.exchange_ids
                checked += 1
    assert checked >= 10


def test_older_and_newer_messages_fold_under_their_number_and_dates(db, conn) -> None:  # noqa: F811
    page = paragraph(db, conn, "6", 948)
    card = page.split("<section class='pl-card'", 1)[1].split("</section>", 1)[0]
    assert re.findall(r"<summary>(.*?)</summary>", card) == [
        "10 earlier messages, February 20 to March 10",
        "7 later messages, March 14 to March 28",
    ]
    view = re.sub(r"<details>.*?</details>", "", card, flags=re.S)
    assert "March 12, 2026" in view and view.count("<td class='w'>") == 4
    # every message of the conversation is on the page, once
    assert len(rows(page)) == 21


def test_every_message_of_a_long_conversation_can_be_reached(conn) -> None:  # noqa: F811
    thread, n = conn.execute(
        "SELECT thread_id, count(*) FROM messages GROUP BY thread_id ORDER BY 2 DESC LIMIT 1"
    ).fetchone()
    assert n > 2 * talk.SIDE
    (rid,) = conn.execute(
        "SELECT id FROM messages WHERE thread_id = ? LIMIT 1", (thread,)
    ).fetchone()
    convo = talk.Files(conn).talk(rid)
    seen: set[str] = set()
    opened: set[str] = set()
    todo = [convo.ids[n // 2]]
    while todo:
        opened.add(here := todo.pop())
        view = talk.around(convo, [convo.pos[here]])
        drawn = talk.drawn([view])
        seen.update(m.id for m in drawn)
        card = talk.card([view], talk.PLAIN)
        assert card.count("<td class='w'>") == len(drawn) <= 2 * talk.SIDE + 2 * talk.NEAR + 1
        on = {unquote(i) for i in re.findall(r"id=([^']+)'>Read on", card)}
        todo += on - opened - set(todo)
    assert seen == set(convo.ids)


def test_a_message_in_a_very_long_exchange_keeps_twenty_on_either_side(conn) -> None:  # noqa: F811
    convo = talk.Files(conn).talk(M(948))
    convo.times = [NOW + timedelta(minutes=i) for i in range(len(convo.ids))]  # all in an hour
    convo.ids = convo.ids * 5
    convo.times = [NOW + timedelta(minutes=i) for i in range(len(convo.ids))]
    middle = len(convo.ids) // 2
    ((a, b),) = talk.around(convo, [middle]).runs
    assert (middle - a, b - middle) == (talk.NEAR, talk.NEAR)
    # two messages with few between them stand in one stretch, not in two with a fold between
    assert len(talk.around(convo, [middle, middle + 2 * talk.NEAR + 1]).runs) == 1
    assert len(talk.around(convo, [middle, middle + 2 * talk.NEAR + 9]).runs) == 2


def test_who_sent_a_message_is_said_without_a_guess(db, conn) -> None:  # noqa: F811
    with conn:
        conn.execute("UPDATE messages SET direction = 'unknown' WHERE id = ?", (M(949),))
        conn.execute(
            "UPDATE messages SET sender_account_id = NULL, sender_raw = NULL WHERE id = ?",
            (M(951),),
        )
        conn.execute("UPDATE messages SET direction = 'incoming' WHERE id = ?", (M(950),))
    sent = {row[2]: row[1] for row in rows(draw(db, "/selection/context", id=M(948)))}
    assert sent["need 2 more by friday"] == "This phone"
    assert sent["friday hard. saturday"] == "5551234, direction not known"
    assert sent["fine"] == "This phone, marked received"
    assert sent["the package will be at marcs"] == "Sender not known"
    # the file may name two senders, or state two directions, and Mabillon then stores none: the
    # page says what is not known, never that the file does not say it
    assert finding(draw(db, "/selection/context", id=M(951))).startswith(
        "Received on March 12, 2026, at 8:11 PM. Who sent it is not known."
    )
    assert "Which way it went is not known." in finding(draw(db, "/selection/context", id=M(949)))


def test_a_message_that_is_only_a_file_names_the_file(db, conn) -> None:  # noqa: F811
    def attach(n: int, *names: str | None) -> None:
        for i, name in enumerate(names):
            conn.execute(
                "INSERT INTO attachments (id, source_id, locator, message_id, file_name)"
                " VALUES (?, 'item1', 'x', ?, ?)",
                (f"att:test:{n}:{i}", M(n), name),
            )

    with conn:
        conn.execute(
            "UPDATE messages SET body = '' WHERE id IN (?, ?, ?)", (M(949), M(951), M(952))
        )
        attach(949, None)
        attach(950, "door code.pdf")
        attach(951, "IMG_0101.HEIC", None)
    said = [row[2] for row in rows(draw(db, "/selection/context", id=M(951)))]
    assert "File with no name, no text" in said
    assert "fine" + "File: door code.pdf" in said  # the words, then the file on its own line
    assert "2 files, no text: IMG_0101.HEIC, one with no name" in said
    assert "No text" in said  # neither words nor a file
    page = draw(db, "/selection/context", id=M(951))
    assert "<h1>A file with no text</h1>" in page
    assert "<h1>No text</h1>" in draw(db, "/selection/context", id=M(952))


def test_a_message_with_no_time_says_what_the_file_gives(db, conn) -> None:  # noqa: F811
    with conn:
        conn.execute(
            "UPDATE messages SET ts_utc = NULL, ts_raw = '0/0/0000 0:00' WHERE id = ?", (M(670),)
        )
    page = draw(db, "/selection/context", id=M(670))
    assert "The file prints “0/0/0000 0:00”, which is not a time Mabillon can read." in finding(
        page
    )
    assert ["No time", "This phone"] in [row[:2] for row in rows(page)]
    assert "<b>No time in the file</b>" in page
    # around it nothing is called earlier or later, and the finding does not count
    card = page.split("<section class='pl-card'", 1)[1].split("</section>", 1)[0]
    assert "earlier" not in card and re.search(r"<summary>\d+ other messages, ", card)
    assert finding(paragraph(db, conn, "15", 670)).startswith(
        "The file gives this message no time, so what was sent around it cannot be told."
    )


# ---------------------------------------------------------------- what is near by


def _same_gaps(conn: sqlite3.Connection, settings: Settings) -> int:  # noqa: F811
    """ui/around.py works a gap out for one pause, core/timeline/gaps.py for the whole case at
    once. Checks that they agree for every pause of every conversation; how many gaps that is."""
    listed = find_gaps(CaseRecords(conn), [], settings)
    files = talk.Files(conn)
    checked = 0
    for (rid,) in conn.execute("SELECT min(id) FROM messages GROUP BY thread_id").fetchall():
        convo = files.talk(rid)
        t = convo.info
        here = [
            g
            for g in listed
            if g.series.source_id == t.source_id
            and (g.series.scope == "phone" or g.series.app == t.app)
            and (g.series.scope != "thread" or g.series.thread_id == t.id)
        ]
        for lo, hi in zip(convo.times, convo.times[1:], strict=False):
            if lo is None or hi is None or hi - lo < timedelta(hours=settings.gap_hours):
                continue
            want = {(g.series.scope, g.start, g.end) for g in here if lo <= g.start and g.end <= hi}
            got = {(g.scope, g.start, g.end) for g in around.gaps(convo, lo, hi, settings)}
            assert got == want, (rid, lo, hi)
            checked += len(want)
    return checked


@pytest.mark.parametrize("hours", [Settings().gap_hours, 24])
def test_a_gap_beside_a_message_is_one_the_gaps_page_lists(conn, hours) -> None:  # noqa: F811
    assert _same_gaps(conn, Settings(gap_hours=hours)) >= 20


def test_a_gap_starts_at_the_later_of_two_messages_in_one_second(db, conn) -> None:  # noqa: F811
    """Some files keep a fraction of a second, which does not sort as text beside a whole one."""
    at = conn.execute("SELECT ts_utc FROM messages WHERE id = ?", (M(965),)).fetchone()[0]
    mother = "thr:item1:WhatsApp:1"
    with conn:
        conn.execute(
            "UPDATE messages SET ts_utc = ? WHERE id = ?", (at.replace("Z", ".250000Z"), M(965))
        )
    _copy_message(conn, M(965), M(9965), thread_id=mother, ts_utc=at.replace("Z", ".750000Z"))
    assert _same_gaps(conn, Settings()) >= 20
    # the app's last message before the gap is the other one, half a second later
    assert finding(draw(db, "/selection/context", id=M(9965))).startswith("The last WhatsApp")
    assert finding(draw(db, "/selection/context", id=M(965))).startswith("Sent by 12125550122")


def test_a_message_at_the_edge_of_a_gap_says_so_first(db) -> None:  # noqa: F811
    page = draw(db, "/selection/context", id=M(965))
    assert finding(page) == (
        "The last WhatsApp message before a gap of 4 days 10 h. Sent by 12125550122 on "
        "March 19, 2026, at 10:48 PM."
    )
    assert "<title>The last message before a gap" in page
    # the message on its other side is in view too, with how much later it came
    assert ["9:12 AM", "This phone", "morning. u at the shop?", "4 days 10 h later"] in rows(page)
    # what the same people sent meanwhile stands on the page: no contact in one app is not none
    assert "SMS on Apple iPhone 13: 15 messages, 3 of them during the gap." in words(page)
    after = draw(db, "/selection/context", id=M(966))
    assert finding(after).startswith("The first WhatsApp message after a gap of 4 days 10 h. Sent")
    assert "In the pause after this one, Gaps lists no WhatsApp message on this phone" in record(
        page
    )


def two_lengths(case: sqlite3.Connection, *calls: str) -> None:
    """Calls of one file as the import stores those whose record writes two different lengths:
    with none, and listed among the calls that write two."""
    case.executemany("UPDATE calls SET duration_s = NULL WHERE id = ?", [(c,) for c in calls])
    import_lists(
        case,
        calls[0],
        {
            "calls_with_two_lengths": {"answered": calls, "open": []},
            "call_lengths_written": {c: ["62 s", "75 s"] for c in calls},
        },
    )


def import_lists(case: sqlite3.Connection, record_id: str, lists: dict) -> None:
    """What the import says of some records in the coverage of their file, beside what it says."""
    table = "calls" if record_id.startswith("call:") else "messages"
    case.execute(
        "UPDATE source_coverage SET payload_json = json_patch(payload_json, ?)"
        f" WHERE source_id = (SELECT source_id FROM {table} WHERE id = ?)",
        (json.dumps(lists), record_id),
    )


def test_a_call_among_the_messages_stands_in_its_place(db, conn) -> None:  # noqa: F811
    own, other = (f"acct:item1:WhatsApp:{n}@s.whatsapp.net" for n in ("12125550111", "12125550122"))
    calls = [
        (901, other, own, "incoming", "2026-03-24T13:15:00Z", 125),
        (902, other, own, "missed", "2026-03-24T13:16:00Z", 0),
        (903, own, other, "outgoing", "2026-03-24T13:17:00Z", None),
        (904, own, other, "outgoing", "2026-03-22T13:17:00Z", 60),  # in the gap: only counted
        (905, own, other, "outgoing", "2026-03-24T13:18:00Z", None),  # its record writes two
    ]
    with conn:
        for n, a, b, way, at, seconds in calls:
            conn.execute(
                "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
                " to_account_id, direction, ts_utc, ts_offset_min, ts_raw, duration_s) VALUES"
                " (?, 'item1', ?, 'dev:item1', 'WhatsApp', ?, ?, ?, ?, 0, 'as printed', ?)",
                (f"call:test:{n}", f"Call Log!{n}", a, b, way, at, seconds),
            )
        two_lengths(conn, "call:test:905")
    page = draw(db, "/selection/context", id=M(966))
    talked = [
        row[:3]
        for row in rows(page)
        if row[0] in ("9:12 AM", "9:15 AM", "9:16 AM", "9:17 AM", "9:18 AM")
    ]
    assert talked == [
        ["9:12 AM", "This phone", "morning. u at the shop?"],
        ["9:15 AM", "12125550122", "WhatsApp call, 2 min"],
        ["9:16 AM", "12125550122", "WhatsApp call, missed"],
        ["9:17 AM", "This phone", "WhatsApp call, length not given"],
        ["9:18 AM", "This phone", "WhatsApp call, two different lengths"],
    ]
    said = record(page)
    assert "4 calls among them, from the call log:" in said
    assert "The phone's call log also holds 7 calls with this number" in said


def test_a_group_is_not_called_two_people(db, conn) -> None:  # noqa: F811
    others = ["acct:item1:Telegram:7001002", "acct:item1:Telegram:7001044"]
    with conn:
        conn.execute("UPDATE threads SET title = 'Garage crew' WHERE id = ?", (TELEGRAM,))
        for account in others:
            conn.execute(
                "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
                (M(948), account),
            )
    page = draw(db, "/selection/context", id=M(948))
    assert "Telegram with Garage crew, on Apple iPhone 13, New York time" in words(page)
    assert "the same two" not in shown(page)
    ex = add_exhibit(
        conn, "Exhibit", "friday hard. saturday", ExcerptSplit.LINE, EXPERT, clock=lambda: NOW
    )
    (match,) = conn.execute(
        "SELECT id FROM exhibit_matches WHERE excerpt_id = ?", (f"exc:{ex.id}#1",)
    ).fetchone()
    assert "5551234 sent a group the same words" in finding(draw(db, "/exhibit/match", id=match))
    # who answered whom is not known in a group
    assert "The reply" not in finding(draw(db, "/exhibit", id=ex.id))


# ---------------------------------------------------------------- how a quote's finding is said


@pytest.mark.parametrize(
    ("typed", "body", "said"),
    [
        ("a b, c", "a b. c", "The phone has a period where the exhibit has a comma."),
        ("a b, c", "a b c", "The exhibit has a comma where the phone has none."),
        ("a b c", "so a b - c", "The phone has a dash where the exhibit has none."),
        ("a, b, c", "a. b! c", "The phone has other punctuation: “a. b! c”."),
        (
            "“a b c",
            "a b c",
            "The marks before or after these words differ. The phone has “a b c”.",
        ),
    ],
)
def test_words_with_other_marks_say_which(typed, body, said) -> None:
    how, spans = quotes.apart(Lookup(typed, 1, loose=1), body, "exhibit")
    assert words(how) == said
    assert spans and body[spans[0][0] : spans[0][1]].startswith("a")


@pytest.mark.parametrize(
    ("typed", "body"), [("a b @ c", "a b # c"), ("a b, 5", "a b. 6"), ("a $5, b", "a €5 b")]
)
def test_another_symbol_or_number_is_never_called_other_punctuation(typed, body) -> None:
    """Not even when a comma differs too: the message can mean something else."""
    how, _ = quotes.apart(Lookup(typed, 1, near=1), body, "exhibit")
    assert words(how) == f"The phone has other symbols or numbers: “{body}”."


def test_each_kind_of_quote_that_needs_a_look_says_what_to_check(db, conn) -> None:  # noqa: F811
    alex = conn.execute("SELECT thread_id FROM messages WHERE id = ?", (M(670),)).fetchone()[0]
    _copy_message(conn, M(948), M(9002), thread_id=alex, ts_utc="2026-03-26T12:00:00Z")
    _reword(conn, "8", '"its done"', '"its all done now"')
    _reword(conn, "9", '"move it\ntonight".', '"move it, tonight". He wrote "see you at the pier".')
    with conn:
        conn.execute("UPDATE govdoc_paragraphs SET ocr = 1 WHERE label = '8'")
    page = draw(db, "/selection")
    assert "<h2>Four quotes need a look</h2>" in page
    table = page.split("<h2>Four quotes need a look</h2>", 1)[1].split("</table>", 1)[0]
    looked = [
        [words(cell) for cell in re.findall(r"<td[^>]*>(.*?)</td>", row)]
        for row in table.split("<tbody>", 1)[1].split("</tr>")[:-1]
    ]
    assert looked == [
        ["Paragraph 6", "“need 2 more by friday”", "In 2 messages. Find the right one by hand."],
        [
            "Paragraph 8",
            "“its all done now”",
            "Not found. The page is a scan, so its words may be misread.",
        ],
        [
            "Paragraph 9",
            "“move it, tonight”",
            "The document has a comma where the phone has none.",
        ],
        ["Paragraph 9", "“see you at the pier”", "Not found."],
    ]
    # an absence is never more than that, and says what was searched
    assert f"<p class='pl-note'>{NEVER}</p>" in page
    assert "Searched: the text of 1,955 messages in item1.xlsx and item2.xlsx." in record(page)
    # the pages those rows lead to say the same of their one message
    link = re.search(r"<a href='/selection/context\?([^']+)'>2 messages</a>", table)[1]
    query = dict(p.split("=", 1) for p in html.unescape(link).split("&"))
    assert unquote(query["id"]) == M(9002) and unquote(query["from"]) == _from(conn, "6")
    # opened at the paragraph's other quote, which is placed, the page says the same of this one
    six = paragraph(db, conn, "6", 951)
    assert "<h2>One quote needs a look</h2>" in six
    assert "In 2 messages. Find the right one by hand." in shown(six)
    maybe = paragraph(db, conn, "6", 9002)
    assert finding(maybe) == (
        "“need 2 more by friday” is in 2 messages, so Mabillon cannot tell which one the document "
        "quotes. This is one of them. See the other, then judge."
    )
    assert "<summary>Both messages with these words</summary>" in maybe
    nine = paragraph(db, conn, "9", 952)
    assert finding(nine) == (
        "“move it, tonight” may be quoted from this message. The document has a comma where the "
        "phone has none."
    )
    assert ["9:50 PM", "This phone", "move it tonight", "May be quoted"] in rows(nine)
    assert NEVER in nine and "item2.xlsx: examiner-curated report" in record(nine)


def test_a_labelled_quote_that_cuts_a_number_short_says_the_number_differs(db, conn) -> None:  # noqa: F811
    """The words after the label are in a message with another amount: neither "Not found" nor
    words with other punctuation, on the list and on the message's own page."""
    _reword(conn, "9", '"move it\ntonight".', '"Petrov: 500 to the lot".')
    with conn:
        conn.execute("UPDATE messages SET body = '$500 to the lot' WHERE id = ?", (M(952),))
    only = "Only the words after a colon or dash were found, in"
    said = words(draw(db, "/selection"))
    assert f"{only} 1 message, with other symbols or numbers." in said
    assert finding(paragraph(db, conn, "9", 952)) == (
        "This message holds only the words after a colon or dash of “Petrov: 500 to the lot”, "
        "with other symbols or numbers, so it may be the one quoted."
    )
    with conn:
        conn.execute("UPDATE messages SET body = '500 to the lot' WHERE id = ?", (M(670),))
    said = words(draw(db, "/selection"))
    assert f"{only} 2 messages, 1 with other symbols or numbers." in said
    assert finding(paragraph(db, conn, "9", 952)).startswith(
        "“Petrov: 500 to the lot” is only in part, the words after a colon or dash, in 2 messages, "
        "1 with other symbols or numbers, so Mabillon cannot tell which one"
    )
    # a message that holds the whole quote is never said to hold only its last words
    with conn:
        conn.execute("UPDATE messages SET body = 'Petrov, 500, to the lot' WHERE id = ?", (M(670),))
    each = (
        "In 2 messages: all its words, with other punctuation, in 1, and only the words after a "
        "colon or dash in 1, with other symbols or numbers. Find the right one by hand."
    )
    assert each in words(draw(db, "/selection"))
    assert finding(paragraph(db, conn, "9", 670)) == (
        f"“Petrov: 500 to the lot” is not found as printed. {each} This is one of them. See the "
        "other, then judge."
    )


def test_a_quote_not_looked_up_leads_to_the_message_that_is_just_that(db, conn) -> None:  # noqa: F811
    with conn:
        conn.execute("UPDATE messages SET body = 'Marc Garage' WHERE id = ?", (M(950),))
    page = draw(db, "/selection")
    fold = page.split("<summary>5 quotes not looked up</summary>", 1)[1].split("</details>", 1)[0]
    assert "A name in the case. 1 message is just that, and it may be the one quoted." in words(
        fold
    ).replace("Marc Garage”", "")
    four = paragraph(db, conn, "4", 950)
    assert finding(four) == (
        "“Marc Garage” was not looked up: a name in the case. This message is just that, so it "
        "may be the one quoted."
    )


def test_a_paragraph_says_what_was_sent_around_its_quotes(db, conn) -> None:  # noqa: F811
    said = {
        "6": "The two messages sent between these quotes are not quoted in the document.",
        "8": "The reply to this message is not quoted in the document.",
        "9": "No other message was found within an hour of this one, in this conversation.",
        "15": "5 messages sent around this quote are not quoted in the document. The quote itself "
        "is only part of a message.",
    }
    audit = selection_audit(conn)
    for label, sentence in said.items():
        unit = _unit(audit, f"¶{label}")
        first = unit.passages[0].picked_ids[0]
        page = draw(db, "/selection/context", id=first, **{"from": anchor(unit.id)})
        assert finding(page) == sentence, label
        # the same count as the list and the report, each message of it noted in the rows
        left = totals([unit], audit.same).left_out
        assert sum(row[3] == "Not quoted" for row in rows(page)) == left
        listed = draw(db, "/selection").split(f"<tr id='{anchor(unit.id)}'>", 1)[1]
        number = re.search(r"<td class='r[^']*'>(.*?)</td>", listed)[1]
        assert number == (str(left) if left else "None")


def test_messages_found_in_two_files_are_drawn_once(db, conn) -> None:  # noqa: F811
    """Paragraph 8's quote is on both phones: one conversation is drawn, the other phone's copy
    is named with its own stored values in the record."""
    page = paragraph(db, conn, "8", 1011)
    assert sum(row[2] == "its done" for row in rows(page)) == 1
    said = record(page)
    assert "The same message is also in item2.xlsx:" in said and "903" in said
    assert "sent at most 2 minutes apart" not in said  # that is said on Quoted messages
    assert "times are at most 2 minutes apart, unless the app or the people differ." in said


# ---------------------------------------------------------------- Quoted messages, in every case


def _two_documents(conn: sqlite3.Connection, title: str = "POLICE REPORT (SYNTHETIC)") -> str:  # noqa: F811
    """A second government document, of one paragraph; the anchor of that paragraph."""
    text = '1. REYES answered "friday hard. saturday".'
    with conn:
        conn.execute(
            "INSERT INTO govdocs (id, source_id, title, doc_kind)"
            " SELECT 'govdoc:test2', source_id, ?, 'police_report' FROM govdocs",
            (title,),
        )
        conn.execute(
            "INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label, char_start,"
            " char_end, text) VALUES ('para:test2:1:1', 'govdoc:test2', 1, 1, '1', 0, ?, ?)",
            (len(text), text),
        )
    return anchor("para:test2:1:1")


def test_the_finding_of_quoted_messages_for_none_one_and_many(db, conn) -> None:  # noqa: F811
    assert finding(draw(db, "/selection")) == (
        "9 messages sent around the government's quotes are not quoted in its document."
    )

    def quote_only(*labels: str) -> None:
        with conn:
            conn.execute(
                "UPDATE govdoc_paragraphs SET text = replace(text, '\"', '') WHERE label NOT IN"
                f" ({','.join('?' * len(labels))})",
                labels,
            )

    quote_only("8", "9", "4")
    assert finding(draw(db, "/selection")) == (
        "1 message sent around the government's quotes is not quoted in its document."
    )
    quote_only("9", "4")
    assert finding(draw(db, "/selection")) == (
        "No other message was found within an hour of the government's quotes."
    )
    _reword(conn, "9", "move it", "bring the dog home")
    page = draw(db, "/selection")
    assert finding(page) == "The document's one quote was not found in the phone records."
    assert "<h2>One quote needs a look</h2>" in page
    assert "Around a quote means" not in shown(page)
    quote_only("4")
    assert finding(draw(db, "/selection")) == (
        "The document puts only names, single words and blacked-out text in quotation marks, so "
        "there is no message to find."
    )
    quote_only("none")
    page = draw(db, "/selection")
    assert finding(page) == (
        "The document puts no words in quotation marks, so there is no message to find."
    )
    assert "<summary>10 tagged messages not quoted in the document</summary>" in page


def test_a_message_whose_record_holds_two_texts_says_so_beside_it(db, conn) -> None:  # noqa: F811
    """In the report's words where the document quotes some of it, and without "the words quoted"
    where it quotes none. The whole of one text is not "only part of" the message."""
    with conn:
        for rid in (M(948), M(949)):
            conn.execute(
                "UPDATE messages SET body = body || ? WHERE id = ?",
                (f"{TEXTS_APART}bring 3 instead", rid),
            )
    short = TWO_TEXTS.replace(", and the words quoted may be in only one of them", "")
    said = shown(draw(db, "/selection/context", id=M(948), **{"from": _from(conn, "6")}))
    talk_, _, record = said.partition("For the record")
    assert talk_.count("bring 3 instead") == 2 and "only part of" not in said
    assert (talk_.count(TWO_TEXTS), talk_.count(short)) == (1, 1), record
    # the page of the one message quotes no words of it
    said = shown(draw(db, "/selection/context", id=M(948))).partition("For the record")[0]
    assert (said.count(TWO_TEXTS), said.count(short)) == (0, 2)
    # the list of quotes names the one, under its table
    unknown = "a record that holds two different texts. Which one was sent is not known."
    assert f"“need 2 more by friday” is in {unknown}" in shown(draw(db, "/selection"))
    lookups = [lk for u in selection_audit(conn).of("document") for lk in u.lookups]
    ids = {p.record_id for lk in lookups for p in lk.places}
    with conn:
        for rid in ids - {M(948)}:
            conn.execute(
                "UPDATE messages SET body = body || ? WHERE id = ?",
                (f"{TEXTS_APART}something else", rid),
            )
    assert f"7 of these quotes are each in {unknown}" in shown(draw(db, "/selection"))


def test_every_message_around_the_quotes_can_be_quoted_too(db, conn) -> None:  # noqa: F811
    _reword(conn, "8", '"its done"', '"its done", and got "nice"')
    with conn:
        conn.execute(
            "UPDATE govdoc_paragraphs SET text = replace(text, '\"', '') WHERE label != '8'"
        )
    # "nice" is a single word, not looked up: a message that is just that may be the one quoted
    assert finding(draw(db, "/selection")) == (
        "Every message found around the government's quotes is or may be quoted in its document."
    )
    assert finding(paragraph(db, conn, "8", 1011)) == (
        "Every message found around this quote is or may be quoted in the document."
    )


def test_case_overview_says_what_was_found_around_the_quotes(db, conn) -> None:  # noqa: F811
    """And so does the page before the report. Neither says that nothing is left out around quotes
    that are tied to no message."""

    def said() -> list[str]:
        overview_page._COUNTED.clear()  # the case is changed here without an entry in its log
        row = re.search(r"<b>Quoted messages</b><span class='f'>(.*?)</span>", draw(db, "/"))[1]
        return [words(row), report_page._quoted(conn) + "."]

    assert said() == [
        "9 messages around the document's quotes are not quoted in it.",
        "9 messages sent around the document's quotes are not quoted in it.",
    ]
    for label, line, page in (
        (
            "9",
            "No message found around the document's quotes is left out.",
            "Every message found around the document's quotes is quoted in it.",
        ),
        ("4", *["No quote in the document is tied to one message."] * 2),  # a name in quotes
        ("none", *["The document quotes no message."] * 2),
    ):
        with conn:
            conn.execute(
                "UPDATE govdoc_paragraphs SET text = replace(text, '\"', '')"
                " WHERE label NOT IN (?, '4') OR ? = 'none'",
                (label, label),
            )
        assert said() == [line, page], label
    overview_page._COUNTED.clear()


def test_a_case_with_no_document_or_no_phone_file_says_what_is_missing(db, conn) -> None:  # noqa: F811
    conn.execute("PRAGMA foreign_keys = OFF")
    held = {
        t: conn.execute(f"SELECT * FROM {t}").fetchall()  # noqa: S608
        for t in ("govdocs", "govdoc_paragraphs")
    }
    with conn:
        for table in held:
            conn.execute(f"DELETE FROM {table}")  # noqa: S608
    page = draw(db, "/selection")
    assert finding(page) == (
        "The case holds no government document yet. Import it in Set up and run."
    )
    # tags of the phone report are still listed, and not measured against a document
    assert "<summary>10 tagged messages</summary>" in page
    assert "quoted in the document" not in shown(page)
    with conn:
        for table, stored in held.items():
            marks = ",".join("?" * len(stored[0]))
            conn.executemany(f"INSERT INTO {table} VALUES ({marks})", stored)  # noqa: S608
        for table in ("messages", "calls"):
            conn.execute(f"DELETE FROM {table}")  # noqa: S608
        conn.execute("DELETE FROM sources WHERE kind != 'govdoc'")
    page = draw(db, "/selection")
    assert finding(page) == (
        "The case holds no phone report yet, so the document's quotes are not looked for. Import "
        "one in Set up and run."
    )
    # the quotes to come are listed, and none is called not found
    said = shown(page)
    assert "need 2 more by friday" in said and "ot found" not in said and "Searched" not in said


def test_two_documents_are_counted_each_on_its_own(db, conn) -> None:  # noqa: F811
    second = _two_documents(conn, f"REPORT {BAD}")
    page = draw(db, "/selection")
    assert finding(page) == ("The case holds two government documents. Each is counted on its own.")
    first, other = page.split(f'<h2><span class="q">REPORT {html.escape(BAD)}</span></h2>', 1)
    assert "<p>9 messages sent around its quotes are not quoted in it.</p>" in first
    assert "<p>3 messages sent around its quotes are not quoted in it.</p>" in other
    # a paragraph is named with its document, and its way back is its own row
    opened = draw(db, "/selection/context", id=M(949), **{"from": second})
    assert f'<h1>Paragraph 1 of <span class="q">REPORT {html.escape(BAD)}</span></h1>' in opened
    assert f"<p class='pl-back'><a href='/selection#{second}'>" in opened
    six = paragraph(db, conn, "6", 948)
    assert "of REPORT <img src=x onerror=alert(1)> quotes one of these four messages." in record(
        six
    )
    assert BAD not in page + opened + six


def test_exhibits_are_told_in_a_row_each_and_many_in_one_fold(db, conn) -> None:  # noqa: F811
    texts = {
        "1": "need 2 more by friday",
        "2": "move it tonight",
        "3": "no such words here",
        "4": "PETROV:",
        "5": "ok",
    }

    def add(label: str) -> None:
        add_exhibit(
            conn, f"Exhibit {label}", texts[label], ExcerptSplit.LINE, EXPERT, clock=lambda: NOW
        )

    for label in "123":
        add(label)
    page = draw(db, "/selection")
    said = re.findall(r"<a href='/exhibit\?id=[^']+'>(.*?)</a>", page)
    assert sorted(map(words, said)) == [
        "Exhibit 1 leaves out 3 messages",
        "Exhibit 2 leaves out no message found around it",
        "Exhibit 3 is not found in the phone records",
    ]
    assert "exhibits, " not in shown(page)
    for label in "45":
        add(label)
    page = draw(db, "/selection")
    fold = page.split("<summary>5 exhibits, 1 of them leaving out messages</summary>", 1)[1]
    said = words(fold.split("</details>", 1)[0].replace("</p>", ". "))
    assert "Exhibit 4 holds no message to look for." in said
    assert "Exhibit 5 is not tied to one message." in said


def test_tagged_messages_no_document_quotes_are_listed_with_their_words(db, conn) -> None:  # noqa: F811
    assert "tagged message" not in draw(db, "/selection").split("For the record", 1)[0]
    with conn:
        conn.execute("UPDATE messages SET bookmarked = 1 WHERE id = ?", (M(949),))
    page = draw(db, "/selection")
    fold = page.split("<summary>1 tagged message not quoted in the document</summary>", 1)[1]
    fold = fold.split("</details>", 1)[0]
    assert "friday hard. saturday" in fold and fold.count("<tr><td>") == 1
    # two of the three others are tagged as well, and quoted
    assert "marked it with a tag. Of the messages sent around it, 1 has no tag." in words(fold)
    assert "The phone files mark 11 messages with a tag, 8 in item1.xlsx" in record(page)
    with conn:
        conn.execute("UPDATE messages SET bookmarked = 1 WHERE id = ?", (M(950),))
    assert "marked them with a tag. Every message found around them has a tag." in words(
        draw(db, "/selection")
    )
    # opened from there, the message's page leads back to the list
    host = {**HOST, "referer": f"http://{HOST['host']}/selection"}
    opened = App(db, expert="Test Expert", port=8765).handle(
        Request("GET", "/selection/context", {"id": M(949)}, host)
    )
    assert "<p class='pl-back'><a href='/selection'>Quoted messages</a>" in opened.text


# ---------------------------------------------------------------- one message


def test_a_message_says_what_else_picks_it_and_what_does_not(db, conn) -> None:  # noqa: F811
    page = draw(db, "/selection/context", id=M(948))
    assert finding(page) == (
        "Sent from this phone on March 12, 2026, at 8:03 PM. Paragraph 6 quotes this message and "
        "it is tagged in item1.xlsx."
    )
    plain = draw(db, "/selection/context", id=M(949))
    assert finding(plain) == "Sent by 5551234 on March 12, 2026, at 8:09 PM."
    assert "It is not quoted in the government's document." in record(plain)
    # the four messages were sent close together; the pauses around them, and what is related
    assert "The message before these came 2 days 8 h earlier, the next one 2 days 1 h later." in (
        record(plain)
    )


def test_a_message_page_that_does_not_exist_is_not_found(db) -> None:  # noqa: F811
    app = App(db, expert="Test Expert", port=8765)
    for query in ({"id": "nope"}, {}, {"id": M(1), "from": "x"}):
        answer = app.handle(Request("GET", "/selection/context", query, dict(HOST)))
        assert answer.status == (404 if query.get("id") != M(1) else answer.status)


def test_a_from_that_is_not_the_messages_paragraph_opens_the_message(db, conn) -> None:  # noqa: F811
    other = _from(conn, "15")  # paragraph 15 does not quote it
    page = draw(db, "/selection/context", id=M(948), **{"from": other})
    assert '<h1>“<span class="q">need 2 more by friday</span>”</h1>' in page


def test_a_message_names_the_claims_whose_evidence_it_is(audited) -> None:
    conn = connect(audited)  # noqa: F811
    try:
        using = [
            claim
            for (claim,) in conn.execute(
                "SELECT DISTINCT a.claim_id FROM evidence_items i JOIN assumptions a"
                " ON a.id = i.assumption_id WHERE i.record_id = ? AND i.stance != 'irrelevant'"
                " ORDER BY 1",
                (M(948),),
            )
        ]
        assert using == ["C03", "C05"]  # and not the three it was looked at for and set aside
        page = draw(audited, "/selection/context", id=M(948))
        assert "Claims that use this message: C03, C05" in shown(page)
        page = draw(audited, "/selection/context", id=M(951))
        assert "Claims that use this message: C03, C06" in shown(page)
        page = draw(audited, "/selection/context", id=M(959))
        assert "this message: C" not in shown(page)
        # on a paragraph's page: the claims taken from it first, then others of its messages
        page = paragraph(audited, conn, "6", 948)
        assert "Claims about these messages: C05, C06, C03" in shown(page)
        assert "Claims about this message: C11, C03, C13" in shown(
            paragraph(audited, conn, "9", 952)
        )
    finally:
        conn.close()


def test_the_way_back_names_an_evidence_item_only_on_its_records_page(audited) -> None:
    """The server logs a link to an evidence item as that record shown, so the way back leads to
    one only where its record is on the page; from another message it leads to the claim."""
    conn = connect(audited)  # noqa: F811
    (item,) = conn.execute(
        "SELECT i.id FROM evidence_items i JOIN assumptions a ON a.id = i.assumption_id"
        " WHERE a.claim_id = 'C05' AND i.record_id = ? LIMIT 1",
        (M(948),),
    ).fetchone()
    conn.close()
    app = App(audited, expert="Test Expert", port=8765)

    def back(record_id: str, opened: str) -> tuple[str, str]:
        host = {**HOST, "referer": f"http://{HOST['host']}{opened}"}
        page = app.handle(Request("GET", "/selection/context", {"id": record_id}, host)).text
        way = re.search(r"<p class='pl-back'><a href='([^']*)'>(.*?)</a>", page)
        return unquote(html.unescape(way[1])), words(way[2])

    assert back(M(948), f"/evidence?id={item}") == (f"/evidence?id={item}", "A record of C05")
    assert back(M(959), f"/evidence?id={item}") == ("/claim?id=C05", "Claim C05")
    assert back(M(948), "/claim?id=C05") == ("/claim?id=C05", "Claim C05")
    assert back(M(948), "/timeline?day=2026-03-12") == ("/timeline", "Timeline")
    # an address the case does not hold, and one of another site, lead to the message's own place
    quoted = f"/selection#{anchor('para:d5661ccd5bf38cb1:1:7')}"
    assert back(M(948), "/claim?id=C99") == (quoted, "Quoted messages")
    assert back(M(948), "/nowhere") == (quoted, "Quoted messages")


# ---------------------------------------------------------------- names and words a source can hold


def test_no_name_or_text_of_a_source_is_read_as_mabillons_words(db, conn) -> None:  # noqa: F811
    """Every name and text a source holds can carry a word the tool never says, or markup: each
    page opens, and cites it as text."""
    odd = f"Deleted leader {BAD}"
    with conn:
        conn.execute("UPDATE sources SET file_name = ? WHERE id = 'item1'", (f"{odd}.xlsx",))
        conn.execute("UPDATE sources SET file_name = ? WHERE id = 'item2'", (f"2 {odd}.xlsx",))
        conn.execute("UPDATE accounts SET display_name = ?", (odd,))
        conn.execute("UPDATE threads SET title = ?", (odd,))
        conn.execute("UPDATE devices SET label = ?, model = ?", (odd, odd))
        conn.execute("UPDATE messages SET sender_raw = ? WHERE direction = 'incoming'", (odd,))
        conn.execute("UPDATE messages SET body = ? WHERE id = ?", (f"fine {odd}", M(950)))
        conn.execute("UPDATE messages SET body = ? WHERE id = ?", (f"night {odd}", M(965)))
        conn.execute("UPDATE messages SET ts_utc = NULL, ts_raw = ? WHERE id = ?", (odd, M(952)))
        conn.execute("UPDATE messages SET bookmarked = 1 WHERE id = ?", (M(950),))
        conn.execute("UPDATE govdocs SET title = ?", (odd,))
        conn.execute(
            "INSERT INTO attachments (id, source_id, locator, message_id, file_name)"
            " VALUES ('att:odd', 'item1', 'x', ?, ?)",
            (M(950), f"{odd}.jpg"),
        )
    _reword(conn, "9", '"move it\ntonight"', f'"i deleted it {BAD}"')
    ex = add_exhibit(
        conn, odd, f"need 2 more by friday\n{odd}", ExcerptSplit.LINE, EXPERT, clock=lambda: NOW
    )
    (match,) = conn.execute(
        "SELECT id FROM exhibit_matches WHERE excerpt_id = ?", (f"exc:{ex.id}#1",)
    ).fetchone()
    pages = [
        draw(db, "/selection"),
        paragraph(db, conn, "6", 948),
        *(draw(db, "/selection/context", id=M(n)) for n in (949, 950, 952, 965)),
        draw(db, "/exhibit", id=ex.id),
        draw(db, "/exhibit/match", id=match),
    ]
    for page in pages:  # draw() saw a 200: the word check refused none
        assert "<img" not in page.split("</style>", 1)[1] and html.escape(BAD) in page


def test_the_pages_are_whole_with_no_name_typed_and_while_an_audit_runs(db, conn) -> None:  # noqa: F811
    six = {"id": M(948), "from": _from(conn, "6")}
    app = App(db, expert=None, port=8765)
    app.jobs.current = Job("audit", db, done=5, total=23)
    try:
        for path, query in (
            ("/selection", {}),
            ("/selection/context", six),
            ("/selection/context", {"id": M(965)}),
        ):
            page = app.handle(Request("GET", path, query, dict(HOST)))
            assert page.status == 200 and finding(page.text)
    finally:
        app.jobs.current = None


def test_an_exchange_is_an_hour() -> None:
    """The pages say "no pause longer than an hour" in words of their own."""
    assert timedelta(hours=1) == EXCHANGE_GAP

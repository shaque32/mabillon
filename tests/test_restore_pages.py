"""One exhibit (/exhibit) and one of its lines (/exhibit/match), plain pages (ui/restore_pages.py):
the finding sentence for none, one and many, what each line that is not placed asks for, the
exhibit put right from its page, and what the page says while it cannot find anything. On
synthetic case01, with the exhibits written here; all data is synthetic.
"""

from __future__ import annotations

import html
import re
import sqlite3
from urllib.parse import unquote

import pytest

from core.casework.jobs import Job
from core.contracts import ExcerptSplit
from core.enrich.records import TEXTS_APART
from core.report.html import TWO_TEXTS, render_report
from core.report.selection import totals
from core.restore.store import (
    MAX_LABEL_CHARS,
    add_exhibit,
    load_excerpts,
    load_exhibits,
    load_matches,
    tally,
)
from core.review import audit_log
from core.selection.audit import selection_audit
from tests.test_quote_pages import BAD, NEVER, draw, finding, shown, words
from tests.test_selection import (  # noqa: F401
    EXHIBIT,
    EXPERT,
    HOST,
    NOW,
    M,
    _copy_message,
    built,
    conn,
    db,
)
from ui.app import App, Request
from ui.pages import link


def add(conn: sqlite3.Connection, text: str, label: str = "Exhibit", split=ExcerptSplit.LINE):  # noqa: ANN001, ANN201, F811
    return add_exhibit(conn, label, text, split, EXPERT, clock=lambda: NOW)


def looks(page: str) -> dict[str, str]:
    """The lines that need a look: each one's name and what to check."""
    if "<table class='pl-list'>" not in page.split("<section class='pl-card'", 1)[0]:
        return {}
    table = page.split("<table class='pl-list'>", 1)[1].split("</table>", 1)[0]
    rows = re.findall(r"<tr><td class='no'>(.*?)</td><td class='w'>.*?</td><td>(.*?)</td>", table)
    return {words(name): words(what) for name, what in rows}


# ---------------------------------------------------------------- what was found, in a sentence


@pytest.mark.parametrize(
    ("text", "said"),
    [
        # one line: found whole, in part, in several messages, with other marks, not found
        (
            "its done",
            "Its one line matches the phone records word for word. The reply is left out.",
        ),
        (
            "got the money ... get it",
            "Its one line is part of a longer message in the phone records. The reply is left out.",
        ),
        ("ok", "Its one line is in 75 messages, so Mabillon cannot tell which one it means."),
        (
            "the package, will be at marcs",
            "Its one line is in the phone records only with other punctuation.",
        ),
        ("bring the cash tonight", "Its one line was not found in the phone records."),
        (
            "PETROV:",
            "The one line typed in is only a name, a time or one word beside them, so there is no "
            "message to find.",
        ),
        # two lines
        (
            "need 2 more by friday\nthe package will be at marcs",
            "Both lines match the phone records word for word. The two messages sent between them "
            "are left out.",
        ),
        (
            "need 2 more by friday\nthe package",
            "Both lines are in the phone records. One quotes only part of its message. The two "
            "messages sent between them are left out.",
        ),
        ("bring the cash\ncome alone please", "Neither line was found in the phone records."),
        ("ok\nbring the cash", "Neither line is tied to one message in the phone records."),
        (
            "its done\nbring the cash",
            "1 of its 2 lines is in the phone records. The reply is left out.",
        ),
        # more
        (
            "need 2 more by friday\nfriday hard. saturday\nfine\nthe package will be at marcs",
            "All 4 lines match the phone records word for word. No other message was found within "
            "an hour of them, in that conversation.",
        ),
        (  # "nice" is one word, not looked up: the reply is just that, and may be the one shown
            "its done\nnice",
            "1 of its 2 lines is in the phone records. Every message found around it is or may be "
            "in the exhibit.",
        ),
        (
            "friday hard. saturday\nfine\nthe package will be at marcs",
            "All 3 lines match the phone records word for word. The message before them is left "
            "out.",
        ),
        (
            "bring the cash\ncome alone please\nsee you at nine then",
            "None of its 3 lines was found in the phone records.",
        ),
        (
            "PETROV:\n3/12/2026 4:15 PM",
            "Every line typed in is only a name, a time or one word beside them, so there is no "
            "message to find.",
        ),
    ],
)
def test_the_finding_is_one_sentence_for_none_one_and_many(db, conn, text, said) -> None:  # noqa: F811
    ex = add(conn, text)
    page = draw(db, "/exhibit", id=ex.id)
    assert finding(page) == said
    # and it is the count the report's Selection section prints
    audit = selection_audit(conn)
    unit = next(u for u in audit.of("exhibit") if u.id == ex.id)
    left = totals([unit], audit.same).left_out
    counted = tally(conn, ex.id).quoted
    assert page.count("<b>Left out</b>") == left  # each of them in view, with its note
    assert ("no message to find" in said) == (counted == 0)


def test_a_line_not_counted_is_named_and_the_finding_leaves_it_out(db, conn) -> None:  # noqa: F811
    ex = add(conn, "PETROV:\nneed 2 more by friday\n3/12/2026 8:03 PM\nits done")
    page = draw(db, "/exhibit", id=ex.id)
    assert finding(page).startswith("Both lines match the phone records word for word. ")
    assert finding(page).endswith(
        "Lines 1 and 3 are each only a name, a time or one word beside them, so they are not "
        "counted."
    )
    one = add(conn, "PETROV:\nneed 2 more by friday", "Another")
    assert finding(draw(db, "/exhibit", id=one.id)).endswith(
        "Line 1 is only a name, a time or one word beside them, so it is not counted."
    )


def test_a_line_that_is_not_placed_says_what_to_check(db, conn) -> None:  # noqa: F811
    text = "need 2 more by friday\nfriday hard, saturday\nok\nbring the cash"
    ex = add(conn, text)
    page = draw(db, "/exhibit", id=ex.id)
    assert "<h2>Three lines need a look</h2>" in page
    assert looks(page) == {
        "Line 2": "The phone has a period where the exhibit has a comma.",
        "Line 3": "In 75 messages. Find the right one by hand.",
        "Line 4": "Not found. Check the typing first.",
    }
    # a line in several messages leads to one of them, which lists the others; a line whose one
    # message is on this page needs no link to it, and stands beside it
    head = page.split("<section class='pl-card'", 1)[0]
    assert head.count("<a href='/exhibit/match?id=") == 1
    assert "<td class='n'>Line 2, close</td>" in page
    # what a line not found means, and what was searched for it, on the same page
    assert f"<p class='pl-note'>{NEVER}</p>" in page
    record = words(page.split("<summary>For the record</summary>", 1)[1])
    assert "Searched: the text of 1,954 messages in item1.xlsx and item2.xlsx." in record
    for name in ("item1.xlsx: examiner-curated report", "item2.xlsx: examiner-curated report"):
        assert name in record
    # the way to the full extractions, when words were not found and a file may hold less
    assert "<a href='/request-letter'>Ask for the full extractions</a>" in page


def _held(conn: sqlite3.Connection, *bodies: str) -> None:  # noqa: F811
    """The first messages of the case, with these words."""
    ids = [r[0] for r in conn.execute("SELECT id FROM messages ORDER BY id LIMIT ?", [len(bodies)])]
    with conn:
        conn.executemany("UPDATE messages SET body = ? WHERE id = ?", zip(bodies, ids, strict=True))


def test_a_line_that_matches_only_in_part_says_which_part(db, conn) -> None:  # noqa: F811
    """Another symbol or number can change what a message says, and words in front of a line can be
    part of it: each is named with the words themselves, and neither is called found as typed."""
    _held(conn, "bring €500 to the lot", "see you at the usual lot", "see you at the usual lot!")
    text = (
        "J.B.: need 2 more by friday\nfriday, hard... saturday\nbring $500 to the lot\n"
        "see you at the usual lot,\nits done"
    )
    page = draw(db, "/exhibit", id=add(conn, text).id)
    assert finding(page).startswith("2 of its 5 lines are in the phone records.")
    assert looks(page) == {
        "Line 1": "“J.B.” beside these words was not compared. It may be a name or a time, or part "
        "of the message.",
        "Line 2": "The phone has other punctuation: “friday hard. saturday”.",
        "Line 3": "The phone has other symbols or numbers: “bring €500 to the lot”.",
        "Line 4": "In 2 messages. Find the right one by hand.",
    }
    assert "word for word" not in finding(page)


@pytest.mark.parametrize(
    ("typed", "said", "asks"),
    [
        ("bring $500 to the lot", "only with other symbols or numbers.", True),
        ("need 2 more, by friday", "only with other punctuation.", False),
    ],
)
def test_the_letter_is_offered_for_what_it_calls_not_located(db, conn, typed, said, asks) -> None:  # noqa: F811
    """The letter lists a line whose symbols or numbers differ as not located, and one with other
    punctuation as found (core/restore/store.py), so the page leads there for the first alone."""
    _held(conn, "bring €500 to the lot")
    page = draw(db, "/exhibit", id=add(conn, typed).id)
    assert finding(page) == f"Its one line is in the phone records {said}"
    assert ("Ask for the full extractions" in page) is asks


def test_nothing_not_found_asks_for_nothing(db, conn) -> None:  # noqa: F811
    page = shown(draw(db, "/exhibit", id=add(conn, "need 2 more by friday").id))
    assert "need a look" not in page and "needs a look" not in page
    assert NEVER not in page and "Ask for the full" not in page


def test_many_lines_to_check_fold_after_the_first_eight(db, conn) -> None:  # noqa: F811
    text = "need 2 more by friday" + "".join(f"\nno such message number {n}x" for n in range(12))
    page = draw(db, "/exhibit", id=add(conn, text).id)
    assert "<h2>12 lines need a look</h2>" in page
    first = page.split("<h2>12 lines need a look</h2>", 1)[1]
    assert first.split("<details>", 1)[0].count("<tr><td class='no'>") == 8
    assert "<details><summary>The other four lines</summary>" in first
    assert first.split("<section", 1)[0].count("<tr><td class='no'>") == 12


def test_messages_typed_in_with_empty_lines_between_are_called_messages(db, conn) -> None:  # noqa: F811
    ex = add(conn, "need 2 more\nby friday\n\nits done", split=ExcerptSplit.BLOCK)
    page = draw(db, "/exhibit", id=ex.id)
    assert finding(page).startswith("Both messages match the phone records word for word.")
    assert ">Message 1</a>" in page and "An empty line between one message and the next." in page


def test_the_messages_stand_once_each_with_the_line_they_are(db, conn) -> None:  # noqa: F811
    """Two conversations, one of them on both phones: drawn once, the other phone's copy named
    in the record with its own values."""
    ex = add(conn, EXHIBIT)
    page = draw(db, "/exhibit", id=ex.id)
    card = page.split("<section class='pl-card' aria-label='The messages'>", 1)[1]
    card = card.split("</section>", 1)[0]
    assert card.count("its done") == 1 and ">Line 4</a>" in card
    assert ">Line 5, in part</a>" in card  # got the money ... get it
    record = page.split("<summary>For the record</summary>", 1)[1]
    assert 'also in <span class="q">item2.xlsx</span>:' in record
    assert "<td>903</td>" in record and "SMS</span> with" in record
    # how a line differs from its message, and what it prints beside the words
    said = words(record)
    assert "Line 3: letter case differs. “3/12/2026 8:11 PM @northstar” was not compared." in said
    assert "“, come” is left out from the middle." in said


def test_the_page_says_so_when_the_report_counts_the_lines_another_way(db, conn) -> None:  # noqa: F811
    """The report's Context Restore section counts what the last search stored: words in several
    messages count as found there, and are to be checked by hand here."""
    ex = add(conn, "need 2 more by friday\nok")
    page = draw(db, "/exhibit", id=ex.id)
    assert finding(page).startswith("1 of its 2 lines is in the phone records.")
    t = tally(conn, ex.id)
    assert (t.found, t.quoted) == (2, 2)
    said = words(page.split("<summary>For the record</summary>", 1)[1])
    assert "The report's Context Restore section counts what the last search stored: 2 of 2" in said
    alike = draw(db, "/exhibit", id=add(conn, "its done", "Another").id)
    assert "Context Restore section counts" not in alike


# ---------------------------------------------------------------- not searched, or not up to date


def test_an_exhibit_not_searched_says_why_and_how_to_search_it(db, conn) -> None:  # noqa: F811
    ex = add(conn, "need 2 more by friday\nits done")
    with conn:
        conn.execute("DELETE FROM exhibit_matches")
        conn.execute("UPDATE exhibit_excerpts SET searched = 'x', source_ids_json = '[]'")
    page = draw(db, "/exhibit", id=ex.id)
    assert finding(page) == (
        "Not searched yet. No message was in the case when this exhibit was last searched."
    )
    assert "<p>Phone messages have been added since.</p>" in page
    assert page.count(">Search again</button>") == 2  # beside it, and at the end
    said = shown(page).lower()
    assert "not found" not in said and "left out" not in said
    # Quoted messages does not call it not found either
    assert "is not searched yet</a>" in draw(db, "/selection")


def test_an_exhibit_searched_before_a_file_was_added_says_so(db, conn) -> None:  # noqa: F811
    ex = add(conn, "need 2 more by friday")
    with conn:
        conn.execute("UPDATE exhibit_excerpts SET source_ids_json = '[\"item1\"]'")
    page = draw(db, "/exhibit", id=ex.id)
    old = page.split("<div class='exh-old'>", 1)[1].split("</form>", 1)[0]
    assert words(old).startswith(
        "This exhibit was last searched before item2.xlsx was added. The report gives no count for "
        "it until you search again."
    )
    assert 'action="/exhibit/rematch"' in old
    with conn:
        conn.execute('UPDATE exhibit_excerpts SET source_ids_json = \'["item1","item2","x"]\'')
    assert "last searched before a phone file was removed." in draw(db, "/exhibit", id=ex.id)
    with conn:
        conn.execute("UPDATE exhibit_excerpts SET matcher_version = '1.0.0'")
    assert "last searched by an older version of Mabillon." in draw(db, "/exhibit", id=ex.id)


# ---------------------------------------------------------------- one line


def _match(conn: sqlite3.Connection, ex_id: str, seq: int, n: int = 0) -> str:  # noqa: F811
    excerpt = next(x for x in load_excerpts(conn, ex_id) if x.seq == seq)
    return load_matches(conn, excerpt.id)[n].id


@pytest.mark.parametrize(
    ("text", "said"),
    [
        (
            "need 2 more by friday",
            "Line 1 of 1. This phone sent the same words on March 12, 2026, at 8:03 PM.",
        ),
        (
            "The Package will be at Marcs",
            "Line 1 of 1. 5551234 sent this phone the same words, apart from letter case, on "
            "March 12, 2026, at 8:11 PM.",
        ),
        (
            "the package",
            "Line 1 of 1. These are only the first words of a message 5551234 sent this phone on "
            "March 12, 2026, at 8:11 PM.",
        ),
        (
            "will be at marcs",
            "Line 1 of 1. These are only the last words of a message 5551234 sent this phone on "
            "March 12, 2026, at 8:11 PM.",
        ),
        (
            "PETROV: got the money ... get it",
            "Line 1 of 1. These are only some of the words of a message sent from this phone on "
            "March 18, 2026, at 5:40 PM. The exhibit leaves out “come” from it. The line also has "
            "“PETROV” beside these words, which Mabillon did not compare.",
        ),
        (
            "need ... friday",
            "Line 1 of 1. These are only some of the words of a message sent from this phone on "
            "March 12, 2026, at 8:03 PM. The exhibit leaves out “2 more by” from it.",
        ),
    ],
)
def test_a_line_says_who_sent_the_same_words_and_when(db, conn, text, said) -> None:  # noqa: F811
    ex = add(conn, text)
    page = draw(db, "/exhibit/match", id=_match(conn, ex.id, 1))
    assert finding(page) == said
    assert "Check the sender and the time against the exhibit." in page


@pytest.mark.parametrize(
    ("text", "found", "said"),
    [
        (
            "The Package will be at Marcs",
            "Its one line matches the phone records word for word. ",
            "One of them is the same words, apart from letter case.",
        ),
        (
            "bring the cash to the lot",
            "Its one line matches the phone records word for word. ",
            "One of them is the same words.",
        ),
        (
            "bring the cash",
            "Its one line is part of a longer message in the phone records. ",
            "These are only the first words of one of them.",
        ),
    ],
)
def test_a_line_found_in_a_record_that_holds_two_texts(db, conn, text, found, said) -> None:  # noqa: F811
    """One of the two is the whole of what the line quotes, or only part of it. Which one was sent
    is not known, so the page never says that anybody sent these words."""
    one = "the package will be at marcs"
    two = f"{one}{TEXTS_APART}bring the cash to the lot"
    with conn:
        assert conn.execute("UPDATE messages SET body = ? WHERE body = ?", (two, one)).rowcount == 1
    ex = add(conn, text)
    page = draw(db, "/exhibit", id=ex.id)
    assert finding(page).startswith(found) and words(page).count(TWO_TEXTS) == 1
    page = draw(db, "/exhibit/match", id=_match(conn, ex.id, 1))
    assert finding(page) == (
        "Line 1 of 1. The record of a message 5551234 sent this phone on March 12, 2026, at "
        f"8:11 PM holds two different texts, and which one was sent is not known. {said}"
    )
    assert words(page).count(TWO_TEXTS) == 1
    assert "bring the cash to the lot" in words(page) and "the package will be at" in words(page)


def test_a_line_in_several_messages_lists_them_and_asks_the_reader(db, conn) -> None:  # noqa: F811
    alex = conn.execute("SELECT thread_id FROM messages WHERE id = ?", (M(670),)).fetchone()[0]
    _copy_message(conn, M(948), M(9002), thread_id=alex, ts_utc="2026-03-26T12:00:00Z")
    ex = add(conn, "need 2 more by friday")
    page = draw(db, "/exhibit/match", id=_match(conn, ex.id, 1))
    assert finding(page).endswith(
        "The words are in 2 messages. See the other, then judge which one the exhibit means."
    )
    each = page.split("<summary>Both messages</summary>", 1)[1].split("</details>", 1)[0]
    assert each.count("<tr><td>") == 2 and each.count(", on this page") == 1


def _by_an_older_search(conn, ex_id: str, seq: int, n: int, spans: str, typed: str) -> str:  # noqa: ANN001, F811
    """A match of a line with message n, as an earlier matcher stored one."""
    match, excerpt = f"xm:test:{seq}", f"exc:{ex_id}#{seq}"
    with conn:
        conn.execute("DELETE FROM exhibit_matches WHERE excerpt_id = ?", (excerpt,))
        conn.execute(
            "INSERT INTO exhibit_matches (id, excerpt_id, record_id, source_id, locator, method,"
            " spans_json, excerpt_spans_json, matcher_version)"
            " VALUES (?, ?, ?, 'item1', ?, 'exact', ?, ?, '1.0.0')",
            (match, excerpt, M(n), f"Chats!{n}", spans, typed),
        )
    return match


def test_a_match_an_older_search_stored_is_not_called_found_now(db, conn) -> None:  # noqa: F811
    """An earlier matcher can have stored a match that a look-up today does not make: its page
    says so, and lists nothing as if there were other messages."""
    ex = add(conn, "its done\nfriday\nneed 2 more by friday")
    # a line that is only a name, a time or one word is not counted any more
    old = _by_an_older_search(conn, ex.id, 2, 948, "[[15, 21]]", "[[0, 6]]")
    page = draw(db, "/exhibit/match", id=old)
    assert finding(page) == (
        "Line 2 of 3. These are only the last words of a message sent from this phone on March 12, "
        "2026, at 8:03 PM. The words typed in are only a name, a time or one word beside them, so "
        "they are not counted."
    )
    marked = {words(m) for m in re.findall(r"<mark>(.*?)</mark>", page)}
    assert marked == {"friday"}
    assert "in 0 messages" not in shown(page) and "Both messages" not in shown(page)
    # and a line that is found in another message now
    old = _by_an_older_search(conn, ex.id, 1, 950, "[[0, 4]]", "[[0, 3]]")
    page = draw(db, "/exhibit/match", id=old)
    assert (
        "The last search found the words here. A search now would not, so search the exhibit again."
    ) in finding(page)


def test_unknown_ids_are_not_found_pages(db) -> None:  # noqa: F811
    app = App(db, expert="Test Expert", port=8765)
    for path in ("/exhibit", "/exhibit/match"):
        for query in ({"id": "nope"}, {}):
            assert app.handle(Request("GET", path, query, dict(HOST))).status == 404


# ---------------------------------------------------------------- correcting it


def _correct(app: App, ex_id: str, **typed: str):  # noqa: ANN202
    """Send the correction form of an exhibit's page, with every hidden field it has."""
    page = app.handle(Request("GET", "/exhibit", {"id": ex_id}, dict(HOST))).text
    form = page.split('action="/exhibit/correct"', 1)[1].split("</form>", 1)[0]
    fields = {}
    for tag in re.findall(r"<input type=[\"']hidden[\"'][^>]*>", form):
        name, value = (re.search(rf"{a}=([\"'])(.*?)\1", tag)[2] for a in ("name", "value"))
        fields[name] = html.unescape(value)
    assert {"id", "token", "next"} <= set(fields)
    return app.handle(Request("POST", "/exhibit/correct", {}, dict(HOST), fields | typed))


def test_correcting_an_exhibit_saves_it_searches_again_and_logs_both_changes(db, conn) -> None:  # noqa: F811
    ex = add(conn, "need 2 moar by friday\nits done", "Exhibit 6")
    app = App(db, expert="Test Expert", port=8765)
    done = _correct(app, ex.id, label=" Exhibit  6A", text="need 2 more by friday\r\nits done")
    assert done.status == 303
    (new,) = load_exhibits(conn)  # the corrected one, in place of the old
    assert new.id != ex.id
    assert (new.label, new.text) == ("Exhibit 6A", "need 2 more by friday\nits done")
    assert (new.split, new.paragraph_id, new.added_by) == (ex.split, ex.paragraph_id, EXPERT)
    assert unquote(done.header("Location")) == f"/exhibit?id={new.id}"
    page = app.handle(Request("GET", "/exhibit", {"id": new.id}, dict(HOST))).text
    assert "Corrected, and searched again." in page
    assert finding(page).startswith("Both lines match the phone records word for word.")
    # nothing stored is edited: the log holds the new one, its search and the old one's removal
    logged = conn.execute(
        "SELECT action, json_extract(payload_json, '$.exhibit_id') FROM audit_log"
        " WHERE action LIKE 'exhibit_%' ORDER BY seq DESC LIMIT 3"
    ).fetchall()
    assert logged == [
        ("exhibit_remove", ex.id),
        ("exhibit_match", new.id),
        ("exhibit_add", new.id),
    ]
    assert audit_log.first_break(conn) is None


@pytest.mark.parametrize(
    ("form", "why"),
    [
        ({}, "Not saved: nothing was changed"),
        ({"text": "need 2 more by friday \r\n"}, "Not saved: nothing was changed"),
        ({"text": "  \r\n "}, "Not saved: paste the exhibit's quoted messages"),
        ({"label": " "}, "Not saved: name the exhibit (up to 120 characters)"),
        ({"label": "x" * (MAX_LABEL_CHARS + 1)}, "Not saved: name the exhibit (up to 120"),
    ],
)
def test_a_correction_refused_keeps_what_was_typed(db, conn, form, why) -> None:  # noqa: F811
    ex = add(conn, "need 2 more by friday", "Exhibit 6")
    app = App(db, expert="Test Expert", port=8765)
    typed = {"label": "Exhibit 6", "text": "need 2 more by friday", **form}
    answer = _correct(app, ex.id, **typed)
    assert answer.status == 303
    assert unquote(answer.header("Location")) == f"/exhibit?id={ex.id}"
    assert [x.id for x in load_exhibits(conn)] == [ex.id]
    page = app.handle(Request("GET", "/exhibit", {"id": ex.id}, dict(HOST))).text
    # the form is open, says why, and holds what was typed
    assert "<details open id='exh-change'>" in page and why in words(page)
    sent = page.split('action="/exhibit/correct"', 1)[1].split("</form>", 1)[0]
    assert f"value='{typed['label']}'" in sent and f"\n{typed['text']}</textarea>" in sent
    # told once: the next time the page opens, it shows the exhibit as it is
    again = app.handle(Request("GET", "/exhibit", {"id": ex.id}, dict(HOST))).text
    assert "Not saved" not in again and "<details open id='exh-change'>" not in again


def test_a_correction_that_is_another_exhibit_of_the_case_is_refused(db, conn) -> None:  # noqa: F811
    one, two = add(conn, "its done", "Exhibit 6"), add(conn, "its dome", "Exhibit 6")
    app = App(db, expert="Test Expert", port=8765)
    _correct(app, two.id, label="Exhibit 6", text="its done")
    assert {x.id for x in load_exhibits(conn)} == {one.id, two.id}  # neither is lost
    page = app.handle(Request("GET", "/exhibit", {"id": two.id}, dict(HOST))).text
    assert "Not saved: this exhibit is already in the case" in words(page)


def test_a_correction_with_no_name_is_refused_and_not_lost(db, conn) -> None:  # noqa: F811
    ex = add(conn, "need 2 moar by friday", "Exhibit 6")
    app = App(db, expert=None, port=8765)
    _correct(app, ex.id, label="Exhibit 6", text="need 2 more by friday")
    assert [x.id for x in load_exhibits(conn)] == [ex.id]
    page = app.handle(Request("GET", "/exhibit", {"id": ex.id}, dict(HOST))).text
    assert "enter your name on the case page before reviewing" in words(page)
    assert "\nneed 2 more by friday</textarea>" in page


def test_correcting_an_exhibit_needs_the_token_and_one_the_case_holds(db, conn) -> None:  # noqa: F811
    ex = add(conn, "its done")
    app = App(db, expert="Test Expert", port=8765)
    form = {"token": "x", "id": ex.id, "label": "a", "text": "b"}
    assert app.handle(Request("POST", "/exhibit/correct", {}, dict(HOST), form)).status == 403
    form |= {"token": app.token, "id": "nope"}
    assert app.handle(Request("POST", "/exhibit/correct", {}, dict(HOST), form)).status == 303
    assert app.flash == ("Not recorded: no such exhibit", True)
    assert [x.id for x in load_exhibits(conn)] == [ex.id]


def test_every_way_to_change_an_exhibit_is_a_button_enter_does_not_press(db, conn) -> None:  # noqa: F811
    page = draw(db, "/exhibit", id=add(conn, "its done").id)
    change = page.split("<details id='exh-change'>", 1)[1]
    for action in ("/exhibit/correct", "/exhibit/rematch", "/exhibit/remove"):
        assert f'<form method="post" action="{action}"' in change
        guarded = change.split(f'action="{action}"', 1)[1].split("</form>", 1)[0]
        assert "class='vh'" in guarded or "disabled" in guarded, action
    # what each does stands beside it
    said = words(change)
    assert "Takes it out of the report too. The audit log keeps its name and hash, not its" in said


def test_the_page_is_whole_with_no_name_typed_and_while_an_audit_runs(db, conn) -> None:  # noqa: F811
    ex = add(conn, "need 2 more by friday\nits done")
    page = draw(db, "/exhibit", expert=None, id=ex.id)
    assert "Both lines match" in finding(page) and 'action="/exhibit/correct"' in page
    app = App(db, expert="Test Expert", port=8765)
    app.jobs.current = Job("audit", db, done=5, total=23)
    try:
        page = app.handle(Request("GET", "/exhibit", {"id": ex.id}, dict(HOST)))
        assert page.status == 200 and "Both lines match" in finding(page.text)
        assert app.handle(
            Request("GET", "/exhibit/match", {"id": _match(conn, ex.id, 1)}, dict(HOST))
        ).status == 200  # fmt: skip
    finally:
        app.jobs.current = None


@pytest.mark.parametrize("date", ["0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z"])
def test_a_message_with_a_date_at_the_edge_of_the_calendar_keeps_the_page_open(
    db,  # noqa: F811
    conn,  # noqa: F811
    date,
) -> None:
    """Some tools write such a date for none. core/selection/audit.py cannot count around it."""
    ex = add(conn, "need 2 more by friday\nfine")
    with conn:
        conn.execute(
            "UPDATE messages SET ts_utc = ?, ts_raw = 'as printed' WHERE id = ?", (date, M(948))
        )
    page = draw(db, "/exhibit", id=ex.id)
    assert finding(page) == (
        "Both lines match the phone records word for word. A date among these messages cannot be "
        "read, so what was sent around them is not counted."
    )
    # both messages are still there, each with the page of its line and its stored values
    fine = _match(conn, ex.id, 2)
    assert (
        f"<a href='{html.escape(link('/exhibit/match', id=fine))}'>March 12, 2026, 8:10 PM" in page
    )
    assert date[:10] in page.split("<summary>For the record</summary>", 1)[1]
    line = draw(db, "/exhibit/match", id=_match(conn, ex.id, 1))
    assert finding(line).startswith("Line 1 of 2. This phone sent the same words")
    assert finding(draw(db, "/exhibit/match", id=fine)) == (
        "Line 2 of 2. This phone sent the same words on March 12, 2026, at 8:10 PM."
    )
    if date.startswith("0001"):  # no such date on the phone's clock, five hours earlier
        assert "The file prints “as printed”, which is not a time Mabillon can read." in finding(
            line
        )


# ---------------------------------------------------------------- names a source can hold


@pytest.mark.parametrize(
    ("label", "title"),
    [
        ("Deleted chats exhibit", "One exhibit"),  # a title has no way to cite the name
        ("Leader's phone", "One exhibit"),
        (f"Exhibit {BAD}", f"Exhibit {html.escape(BAD)}"),
    ],
)
def test_an_exhibit_of_any_name_opens_with_its_name_cited(db, conn, label, title) -> None:  # noqa: F811
    """The name is the expert's or the court's, never Mabillon's words: a page that held one of
    the words the tool never says was refused before."""
    ex = add(conn, f"need 2 more by friday\nno such words {BAD}", label)
    exhibit = draw(db, "/exhibit", id=ex.id)
    for page in (
        exhibit,
        draw(db, "/exhibit/match", id=_match(conn, ex.id, 1)),
        draw(db, "/selection"),
    ):
        assert BAD not in page and html.escape(label) in page
    assert re.search(r"<title>(.*?)</title>", exhibit)[1].startswith(title)


def test_the_reports_own_words_for_the_exhibit_are_unchanged(conn) -> None:  # noqa: F811
    ex = add(conn, EXHIBIT, "Government Exhibit 4")
    report = render_report(conn)
    assert "4 of 6 quoted messages found" in report and ex.sha256 in report

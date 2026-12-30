"""Five things the screen, the report or the request letter said that could be untrue (page review,
2026-12-25): an exhibit's count, the letter, related threads, a missing case file, and the page
after an unexpected error. All data is synthetic."""

from __future__ import annotations

import io
import random
import re
import shutil
import sqlite3
import time
from datetime import UTC, datetime
from html import unescape
from itertools import permutations, product
from pathlib import Path

import pytest

from core import encryption
from core.audit.invariants import check_report_text
from core.casework import protect
from core.contracts import ExcerptSplit, MatchMethod, SourceRef
from core.db import CaseFileMissing, apply_schema, connect, connect_existing
from core.enrich.records import TEXTS_APART
from core.report.html import render_report
from core.report.letter import letter_body, request_letter
from core.report.record_names import Labels, RecordNames
from core.report.restore import NO_RELATED, exhibit_section, other_symbols_text
from core.restore import match
from core.restore.fold import fold
from core.restore.match import (
    WORD_RE,
    Body,
    Found,
    Index,
    cuts_short,
    find,
    find_every,
    spaced_thousands,
    verify,
    whole_numbers,
)
from core.restore.store import add_exhibit, load_excerpts, load_matches, tally
from core.restore.view import related_threads
from core.review import audit_log
from core.selection.audit import label_unsure, lookup_note, reworded
from core.selection.picks import exhibit_lookups, look_up
from eval import run_pipeline
from eval.fidelity.numbers import cuts
from tests.test_restore_match import _found, _index
from ui.app import App, Request

EXPERT = "expert:Test Expert"
PASS = "correct horse battery staple"
NOW = datetime(2026, 12, 25, tzinfo=UTC)
HOST = {"host": "127.0.0.1:8765"}


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("faults") / "case01.db"
    run_pipeline.build_case("case01", path).close()
    return path


@pytest.fixture
def db(built, tmp_path) -> Path:
    copy = tmp_path / "case.db"
    shutil.copy(built, copy)
    return copy


@pytest.fixture
def conn(db):
    c = connect(db)
    yield c
    c.close()


def _add(conn: sqlite3.Connection, text: str, split: str = "line", label: str = "Exhibit 4"):
    return add_exhibit(conn, label, text, ExcerptSplit(split), EXPERT, clock=lambda: NOW)


def _app(db: Path) -> App:
    return App(db, expert="Test Expert", port=8765)


def _get(app: App, path: str, **query: str):
    return app.handle(Request("GET", path, query, dict(HOST)))


def _words(page: str) -> str:
    """What a page says, as a reader sees it."""
    main = re.sub(r"<svg.*?</svg>", "", page[page.index("<main") :], flags=re.S)
    main = re.sub(r"</?(?:a|b|span|mark|small)\b[^>]*>", "", main)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", main)).split())


# ---------------------------------------------------------------- 1. the exhibit's count

ABOVE = "Petrov 8:03 PM\nneed 2 more by friday\n\n5551234 8:09 PM\nfriday hard. saturday"
OWN_LINES = "Petrov\n8:03 PM\nneed 2 more by friday\n5551234\n8:09 PM\nfriday hard. saturday"


@pytest.mark.parametrize(
    "excerpt",
    [
        "Petrov 8:03 PM\nneed 2 more by friday",
        "Petrov, 8:03 PM EDT\nneed 2 more by friday",
        "Petrov\n8:03 PM\nneed 2 more by friday",
        "@northstar 8:03 PM\r\nneed 2 more by friday",
        "Thursday, March 12, 2026 at 8:03 PM\nneed 2 more by friday".replace(" at ", " "),
        "3/12/2026\nneed 2 more by friday",
        "need 2 more by friday 8:03 PM",
        "need 2 more by friday\n8:03 PM",
        "need 2 more by friday (Mar 12, 8:03 PM)",
        '"need 2 more by friday." 20:03',
        "Petrov: need 2 more by friday 8:03 PM",
        "need 2 more by friday 8:03 PM 3/12/2026",
        "need 2 more by friday 8:03 PM, Mar 12",
        "need 2 more by friday 3/12/2026 8:03 PM",
    ],
)
def test_a_name_and_time_beside_a_message_are_set_aside(excerpt: str) -> None:
    got = _found(excerpt, "hello", "need 2 more by friday")
    assert [(rid, words) for rid, _method, words in got] == [("msg:s:2", ["need 2 more by friday"])]


@pytest.mark.parametrize(
    ("excerpt", "body"),
    [
        ("meet at 8:03 PM\nbring the car", "bring the car"),  # a sentence above, not a label
        ("I said no\nbring the car", "bring the car"),  # no time above
        ("see you at 8:03 PM", "see you at marcs"),  # the message goes on: another message
        ("see you at 8:03", "see you at 9:15"),
        ("ok 8:03 PM", "ok"),  # one word is too common to place
        ("bring the car by 8:03 tomorrow", "bring the car by"),  # words after the time
    ],
)
def test_words_are_not_set_aside_as_a_name_or_time(excerpt: str, body: str) -> None:
    assert _found(excerpt, body) == []


def test_a_message_that_holds_a_time_is_found_whole_first() -> None:
    got = _found("see you at 8:03 PM", "see you at", "see you at 8:03 PM")
    assert got == [("msg:s:2", MatchMethod.EXACT, ["see you at 8:03 PM"])]
    every = find_every("see you at 8:03 PM", _index("see you at", "see you at 8:03 PM"), times=True)
    assert [f.record_id for f in every.found] == ["msg:s:2"]


def test_verify_refuses_words_left_after_the_match() -> None:
    idx = _index("bring the car")
    (f,) = find("bring the car", idx).found
    assert verify("bring the car 8:03 PM", "bring the car", f)
    assert not verify("bring the car tonight", "bring the car", f)
    assert not verify("bring the car 8:03 PM", "bring the car home", f)


def test_words_a_document_quotes_never_lose_a_time(conn) -> None:
    idx = Index.from_db(conn)
    assert look_up(conn, "need 2 more by friday 8:03 PM", 1, idx, whole=True).found == 0
    assert len(look_up(conn, "need 2 more by friday 8:03 PM", 1, idx).places) == 1


@pytest.mark.parametrize(("text", "split", "aside"), [(ABOVE, "block", 0), (OWN_LINES, "line", 4)])
def test_a_screenshot_typed_as_the_phone_shows_it_counts_its_messages(
    conn, text: str, split: str, aside: int
) -> None:
    ex = _add(conn, text, split)
    t = tally(conn, ex.id)
    assert (t.found, t.quoted, len(t.aside)) == (2, 2, aside)
    assert "- Exhibit 4:" not in request_letter(conn)
    html = render_report(conn)
    check_report_text(html)
    assert "2 of 2 quoted messages found in the extraction." in html
    assert (f"{aside} lines are not counted" in html) is bool(aside)
    looked = exhibit_lookups(conn, ex.id, Index.from_db(conn))  # the Selection audit agrees
    assert [bool(lk.places) for lk in looked if not lk.skipped] == [True, True]
    assert "2 of 2 quoted messages placed" in html


def test_a_message_not_found_still_counts_and_reaches_the_letter(conn) -> None:
    ex = _add(conn, "Petrov\n8:03 PM\nwe never talked about this\nOkay then")
    t = tally(conn, ex.id)
    assert (t.found, t.quoted, t.missing) == (0, 2, 2)
    assert "Exhibit 4: 2 of 2 quoted messages not located" in request_letter(conn)


def test_a_name_or_time_that_is_a_whole_message_is_a_message(conn) -> None:
    rid = conn.execute("SELECT id FROM messages WHERE body = 'its done' LIMIT 1").fetchone()[0]
    with conn:
        conn.execute("UPDATE messages SET body = '12:31' WHERE id = ?", (rid,))
    ex = _add(conn, "12:31")
    assert (tally(conn, ex.id).found, tally(conn, ex.id).quoted) == (1, 1)


def test_an_exhibit_not_searched_is_not_counted_as_not_found(tmp_path) -> None:
    db = tmp_path / "case.db"
    c = connect(db)
    apply_schema(c)
    ex = _add(c, "need 2 more by friday\nfriday hard. saturday")
    assert not tally(c, ex.id).searched
    html = render_report(c)
    assert "Not searched yet" in html and "0 of 2 quoted messages found" not in html
    c.close()
    app = _app(db)
    for page in (_get(app, "/exhibits"), _get(app, "/exhibit", id=ex.id)):
        assert page.status == 200 and "Not searched yet" in page.text and "0 of 2" not in page.text


@pytest.mark.parametrize("line", ["Friday confirmed", "today paid", "paid today 8:03 PM"])
def test_a_day_that_is_a_word_of_the_message_is_not_a_printed_time(conn, line: str) -> None:
    ex = _add(conn, line)
    assert (tally(conn, ex.id).found, tally(conn, ex.id).quoted) == (0, 1)
    assert "Exhibit 4: 1 of 1 quoted message not located" in request_letter(conn)


@pytest.mark.parametrize("line", ["Today", "Today 8:03 PM", "Petrov today 8:03 PM", "Thu, Mar 12"])
def test_a_day_printed_with_a_time_or_alone_is_not_counted(conn, line: str) -> None:
    ex = _add(conn, line + "\nneed 2 more by friday")
    assert (tally(conn, ex.id).found, tally(conn, ex.id).quoted) == (1, 1)


@pytest.mark.parametrize(
    "line", ["(212) 555-0111", "+1 (212) 555-0111: ok", "212.555.0111:", "+1 212 555 0111 8:03 PM"]
)
def test_a_number_as_a_phone_shows_it_is_a_name(conn, line: str) -> None:
    held = "SELECT 1 FROM accounts WHERE identifier = '+12125550111'"
    assert conn.execute(held).fetchone()
    ex = _add(conn, line + "\nneed 2 more by friday")
    assert (tally(conn, ex.id).found, tally(conn, ex.id).quoted) == (1, 1)


def test_a_phrase_said_twice_is_found_at_the_messages_end() -> None:
    assert _found("call me 8:03 PM", "call me. please call me")
    assert _found("call me 8:03 PM", "call me. please call me back") == []
    (f,) = find("call me 8:03 PM", _index("call me. please call me")).found
    assert f.spans == ((16, 23),)


@pytest.mark.parametrize(
    ("excerpt", "body", "beside"),
    [
        # the time may be the message's own last word
        ("meet me at 8:03 PM", "meet me at", "8:03 PM"),
        ("call at 9:00", "call at", "9:00"),
        # no name
        (
            "MEET ME AT 8:00 PM\nneed 2 more by friday",
            "need 2 more by friday",
            "MEET ME AT 8:00 PM",
        ),
        # not in this case
        ("Danny 8:00 PM\nneed 2 more by friday", "need 2 more by friday", "Danny 8:00 PM"),
    ],
)
def test_words_or_a_time_the_match_does_not_cover_are_said(conn, db, excerpt, body, beside) -> None:
    rid = conn.execute("SELECT id FROM messages WHERE body = 'its done' LIMIT 1").fetchone()[0]
    with conn:
        conn.execute("UPDATE messages SET body = ? WHERE id = ?", (body, rid))
    ex = _add(conn, excerpt, "block")
    t = tally(conn, ex.id)
    assert t.found == 1 and len(t.unsure) == 1
    said = "In 1 of those found, the exhibit prints words or a time beside the message that the"
    cannot = "Mabillon cannot tell whether it is a name or time printed beside the message or part"
    m = load_matches(conn, load_excerpts(conn, ex.id)[0].id)[0]
    app = _app(db)
    html = render_report(conn)
    assert said in html and cannot in html
    # the screen names the very words, on the exhibit's page and on its line's
    for path, id in (("/exhibit", ex.id), ("/exhibit/match", m.id)):
        page = _words(_get(app, path, id=id).text)
        assert (
            f"“{beside}” beside these words was not compared. It may be a name or a time, or part "
            "of the message."
        ) in page
        assert "word for word" not in page


def test_a_known_name_and_time_in_front_need_no_warning(conn) -> None:
    ex = _add(conn, "Petrov 8:03 PM\nneed 2 more by friday\n\n3/12/2026 PETROV: its done", "block")
    t = tally(conn, ex.id)
    assert (t.found, t.unsure) == (2, frozenset())
    assert "the match does not cover" not in render_report(conn)


def test_an_exhibit_searched_before_the_change_shows_no_count(conn, db) -> None:
    ex = _add(conn, "Petrov 8:03 PM\nneed 2 more by friday", "block")
    excerpt = load_excerpts(conn, ex.id)[0]
    with conn:  # as matcher 1.0.0 left it: nothing found
        conn.execute("DELETE FROM exhibit_matches WHERE excerpt_id = ?", (excerpt.id,))
        conn.execute(
            "UPDATE exhibit_excerpts SET matcher_version = '1.0.0' WHERE id = ?", (excerpt.id,)
        )
    html = render_report(conn)
    check_report_text(html)
    assert "0 of 1" not in html and "earch again" in html and "older matcher version" in html
    app = _app(db)
    for page in (_get(app, "/exhibits").text, _get(app, "/exhibit", id=ex.id).text):
        assert "0 of 1" not in page and "earch again" in page
        assert "last searched by an older version of Mabillon" in page


def test_a_long_exhibit_is_counted_in_time(conn) -> None:
    start = time.perf_counter()
    ex = _add(conn, "Danny: we - go (now) 8:03 PM\n" * 2000, "block")
    added = time.perf_counter()
    tally(conn, ex.id)
    assert time.perf_counter() - added < 5  # it took 50 s at this length
    assert added - start < 60  # it took 265 s where 10 s were enough


def test_a_line_of_many_label_marks_is_searched_in_time() -> None:
    """Twenty places where a label might end, over 2,000 messages that hold every word."""
    words = [f"word{chr(97 + i)}" for i in range(22)]
    line = " - ".join(words[:-1]) + " 5 " + words[-1]
    held = " ".join(words)
    index = Index([Body(str(i), "s", str(i), f"{held} {i}") for i in range(2000)])
    for search in (find, find_every):
        start = time.perf_counter()
        assert not search(line, index).found
        assert time.perf_counter() - start < 10  # it took 76 s


_LETTERS = [f"word{chr(97 + i)}" for i in range(20)]
_NAMES = "Anna Boris Clara Dmitri Elena Felix Greta Hugo Irina Jonas".split()


@pytest.mark.parametrize(
    ("line", "held"),
    [
        (
            " | ".join(f"L{i}: {w}" for i, w in enumerate(_LETTERS)) + " 500 now",
            " ".join(f"L{i} {w}" for i, w in enumerate(_LETTERS)) + " {} now",
        ),
        (": ".join(_NAMES) + ": bring 500 now", " ".join(_NAMES) + " bring {} now"),
        (" - ".join(["owe 500", *_LETTERS]), " - ".join(["owe {}", *_LETTERS])),
    ],
)
def test_a_line_that_every_message_holds_with_another_number_is_searched_in_time(
    line, held
) -> None:
    index = Index([Body(str(i), "s", str(i), held.format(501 + i)) for i in range(2000)])
    start = time.perf_counter()
    every = find_every(line, index)
    assert not every.found and len(every.cut) == 2000
    assert time.perf_counter() - start < 15  # the first took 119 s


def test_a_message_a_part_not_counted_was_found_in_is_not_called_left_out(conn) -> None:
    ex = _add(conn, "need 2 more by friday\nfriday")
    lk = exhibit_lookups(conn, ex.id, Index.from_db(conn))[1]
    held = conn.execute("SELECT id FROM messages WHERE body LIKE 'friday hard%'").fetchone()[0]
    assert lk.skipped and not lk.places and held in lk.hits


def _marks_changed(rng: random.Random, body: str) -> str:
    """The same words with a mark added, dropped, doubled or curled, or one stray quotation mark."""
    words = body.split()
    i = rng.randrange(len(words) - 1)
    how = rng.randrange(6)
    if how == 0:
        words[i] += rng.choice([",", ".", "!", " -", ";"])
    elif how == 1:
        words[i] = words[i].rstrip(".,!?;:") or words[i]
    elif how == 2:
        words[i] += "..."
    elif how == 3:
        return rng.choice("\"'“”‘’«") + body
    elif how == 4:
        return body + rng.choice("\"'“”‘’»")
    else:
        return body.replace("'", rng.choice("’‘")) + rng.choice(["!", "?!", " ."])
    return " ".join(words)


def test_generated_lines_read_the_same_in_all_three_places(conn) -> None:
    """Context Restore, the Selection audit and the request letter, on lines whose words are in a
    message and on lines whose words are in none."""
    rng = random.Random(389)  # noqa: S311
    bodies = [
        b
        for (b,) in conn.execute("SELECT DISTINCT body FROM messages ORDER BY body")
        if len(WORD_RE.findall(b)) >= 4 and "\n" not in b
    ]
    held = [" ".join(WORD_RE.findall(fold(b).text)) for b in bodies]
    present = [_marks_changed(rng, rng.choice(bodies)) for _ in range(300)]
    absent = []
    while len(absent) < 300:
        words = rng.choice(bodies).split()
        words.insert(rng.randrange(1, len(words)), rng.choice(["harbor", "ledger", "violet"]))
        line = _marks_changed(rng, " ".join(words))
        if not any(" ".join(WORD_RE.findall(fold(line).text)) in h for h in held):
            absent.append(line)
    index, seen = Index.from_db(conn), 0
    ex = _add(conn, "\n".join(present + absent))
    t, other = tally(conn, ex.id), reworded(conn, ex.id)
    looked = {lk.seq: lk for lk in exhibit_lookups(conn, ex.id, index)}
    html, letter = render_report(conn), request_letter(conn)
    section = html.split("<h4>Quoted message ")
    for x in load_excerpts(conn, ex.id):
        lk, found = looked[x.seq], bool(load_matches(conn, x.id))
        block = next(b for b in section if b.startswith(f"{x.seq}</h4>"))
        assert found == bool(lk.found)
        assert (x.id in other) == bool(lk.loose and not lk.found)
        assert ("Not found word for word." in block) == (x.id in other)
        assert ("Not found in the messages searched." in block) == (not found and x.id not in other)
        assert found or x.id in other or x.text in absent, x.text
        if x.text in absent and (found or x.id in other):  # only words after a printed label
            assert x.id in t.unsure or lk.before, x.text
        seen += x.id in other
    assert seen > 50
    missing = t.missing - len(other)
    assert f"Exhibit 4: {missing} of {t.quoted} quoted messages not located" in letter
    apart = [i for i, lk in other.items() if label_unsure(conn, lk)]
    assert f"{len(other) - len(apart)} quoted messages are not listed as not located. The" in letter
    assert f"(Exhibit 4: {len(apart) + len(t.unsure)}), but the exhibit prints" in letter


@pytest.mark.parametrize(
    ("line", "warned"),
    [
        ("need 2 more, by friday", False),
        ("“need 2 more by friday", False),
        ("Petrov 8:03 PM\nneed 2 more, by friday", False),
        ("she wrote: need 2 more, by friday", True),
    ],
)
def test_the_same_words_with_other_marks_are_said_as_such(conn, db, line, warned) -> None:
    ex = _add(conn, line, "block")
    (rid,) = [r for lk in reworded(conn, ex.id).values() for r in lk.hits]
    locator = conn.execute("SELECT locator FROM messages WHERE id = ?", (rid,)).fetchone()[0]
    letter = request_letter(conn)
    assert "- Exhibit 4:" not in letter and "1 quoted message is not listed as not" in letter
    assert ("(Exhibit 4: 1), but the exhibit prints words" in letter) is warned
    assert ("a message holds the same words" in letter) is not warned
    html = render_report(conn)
    check_report_text(html)
    assert "0 of 1 quoted message found" in html and "Not found word for word." in html
    assert "For 1 more, a message holds the same words with different punctuation" in html
    assert "Not found in the messages searched" not in html.split("Exhibit text as pasted")[0]
    assert locator in html
    assert ("in front of the words was not compared" in html) is warned
    page = _get(_app(db), "/exhibit", id=ex.id).text
    check_report_text(page)
    said = _words(page)
    assert "Its one message is in the phone records only with other punctuation." in said
    assert "Not found" not in said and "not found" not in said
    sheet, row = locator.split("!")  # as every message on the screen is named, in the last fold
    assert f"{sheet} sheet" in said and f"<tr><td>{row}</td>" in page
    assert ("in front of these words was not compared" in said) is warned


@pytest.mark.parametrize("words", ["need 2 more by friday", "need 2 more, by friday"])
@pytest.mark.parametrize(
    ("before", "warned"),
    [
        ("he will bring the gun tonight: ", True),
        ("bring the gun tonight - ", True),
        ("", False),
        ("Petrov: ", False),
        ("3/12/2026 8:03 PM Petrov: ", False),
        ("(212) 555-0111: ", False),
    ],
)
def test_words_not_compared_are_never_silent_in_the_letter(conn, words, before, warned) -> None:
    _add(conn, before + words)
    letter = request_letter(conn)
    check_report_text(letter)
    assert ("(Exhibit 4: 1), but the exhibit prints words or a time" in letter) is warned


def _say(conn: sqlite3.Connection, *bodies: str) -> None:
    ids = [
        r[0] for r in conn.execute("SELECT id FROM messages ORDER BY id LIMIT ?", (len(bodies),))
    ]
    with conn:
        conn.executemany("UPDATE messages SET body = ? WHERE id = ?", zip(bodies, ids, strict=True))


@pytest.mark.parametrize(
    ("quoted", "held"),
    [
        ("bring $500 to the lot", "bring €500 to the lot"),
        ("bring $500, to the lot", "bring 500 to the lot"),
        ("sure thing, boss 👎", "sure thing boss 👍"),
        ("sure thing, boss 🔫🔪", "sure thing boss"),
        ("got 2.5 kilos for him", "got 2, 5 kilos for him"),
        ("move it by -5, then stop", "move it by 5 then stop"),
        ("ok see you there :)", "ok see you there :("),
        ("take 50%, not more", "take 50 not more"),
        ("half, so 1/2 kilo", "half so 1 2 kilo"),
    ],
)
def test_another_symbol_or_number_is_never_called_other_punctuation(conn, quoted, held) -> None:
    _say(conn, held)
    ex = _add(conn, quoted)
    (lk,) = exhibit_lookups(conn, ex.id, Index.from_db(conn))
    assert (lk.found, lk.loose, lk.near) == (0, 0, 1) and not lk.places and lk.hits
    assert not reworded(conn, ex.id)
    assert "Exhibit 4: 1 of 1 quoted message not located" in request_letter(conn)
    assert lookup_note(lk) == (
        "Not found as printed. The same words with other symbols or numbers are in 1 message, so "
        "it is not placed and it is marked as may be quoted."
    )


@pytest.mark.parametrize(
    ("quoted", "held"),
    [
        ("bring $500, to the lot", "Bring $500 to the lot"),
        ("sure thing, boss 👍🏽", "sure thing boss 👍"),
        ("call 555-1234, now", "call 555 1234 now"),
        ("see you 12/25, 2 of us are coming", "see you 12/25,2 of us are coming"),
        ("be here at 5pm. 2 of us are coming", "be here at 5pm.2 of us are coming"),
        ("bring 2, 3, 4 or 5", "bring 2,3,4 or 5"),
        ("call 555-0199, 2 of us", "call 555-0199,2 of us"),
        ("see you tmrw. 2 of us", "see you tmrw.2 of us"),
        ("be there 5 - 6 pm, ok", "be there 5–6 pm ok"),
        ("got 2.5 kilos, for him", "got 2.5 kilos for him"),
        ("half, so ½ kilo", "half so 1/2 kilo"),
        ("half, so a½ kilo", "half so a1/2 kilo"),
        ("he paid 500 €, all of it", "he paid 500€ all of it"),
    ],
)
def test_the_same_symbols_and_numbers_leave_only_punctuation(conn, quoted, held) -> None:
    _say(conn, held)
    ex = _add(conn, quoted)
    (lk,) = exhibit_lookups(conn, ex.id, Index.from_db(conn))
    assert (lk.found, lk.loose, lk.near) == (0, 1, 0)
    assert len(reworded(conn, ex.id)) == 1


def test_an_exhibit_lists_only_the_messages_with_other_punctuation(conn) -> None:
    _say(conn, "bring $500 to the lot", "bring €500 to the lot")
    ex = _add(conn, "bring $500, to the lot")
    section = exhibit_section(conn, ex)
    assert "The same words with different punctuation are in 1 message, so" in section
    assert "bring $500 to the lot" in section and "€500" not in section


def test_an_exhibit_shows_the_message_with_another_symbol_and_still_calls_it_a_miss(conn) -> None:
    _say(conn, "bring €500 to the lot")
    ex = _add(conn, "bring $500 to the lot")
    section = exhibit_section(conn, ex)
    assert "0 of 1 quoted message found" in section
    assert "Not found in the messages searched." in section
    assert (
        "The same words with other symbols or numbers are in 1 message. Check this line against "
        "the exhibit." in section
    )
    assert "bring €500 to the lot" in section and "different punctuation" not in section
    letter = request_letter(conn)
    assert "Exhibit 4: 1 of 1 quoted message not located" in letter and "€500" not in letter


def test_both_kinds_are_counted_apart(conn) -> None:
    _say(conn, "bring $500 to the lot", "bring €500 to the lot", "bring $500, to the lot")
    index = Index.from_db(conn)
    notes = [
        lookup_note(look_up(conn, words, 1, index))
        for words in ("bring $500; to the lot", "bring $500 to the lot")
    ]
    assert notes == [
        "Not found as printed. The same words with different punctuation are in 2 messages, and "
        "with other symbols or numbers in 1 more message, so it is not placed and they are marked "
        "as may be quoted.",
        "Found in 1 message, and the same words with different punctuation in 1 more message and "
        "with other symbols or numbers in 1 more message. Code does not decide which one is "
        "meant. Not placed.",
    ]


@pytest.mark.parametrize(
    ("contact", "before", "warned"),
    [
        ("Jake gym", "gym: ", True),
        ("Jake gym", "Gym: ", True),
        ("Jake Gym", "gym: ", True),
        ("Jake gym", "Jake: ", False),
        ("Jake gym", "jake gym: ", False),
        ("mom", "mom: ", False),
        ("Иван Петров", "Петров: ", False),
    ],
)
def test_a_common_word_of_a_contacts_name_is_not_taken_for_a_sender(
    conn, contact, before, warned
) -> None:
    with conn:
        conn.execute(
            "UPDATE contacts SET name = ? WHERE id = (SELECT min(id) FROM contacts)", (contact,)
        )
    ex = _add(conn, before + "need 2 more by friday")
    assert bool(tally(conn, ex.id).unsure) is warned


def test_more_messages_than_are_shown_are_never_called_all_of_them(conn) -> None:
    ids = [r[0] for r in conn.execute("SELECT id FROM messages ORDER BY id LIMIT 30")]
    with conn:
        conn.executemany(
            "UPDATE messages SET body = 'see you at the usual lot' WHERE id = ?",
            [(i,) for i in ids],
        )
    _add(conn, "see you at the usual lot")
    page = render_report(conn)
    assert "Each is shown" not in page
    assert "25 messages holding it are shown; check which one the exhibit means." in page
    assert "Found in 30 messages; the first 25 are shown" in page


def test_a_time_not_compared_is_said_beside_a_name_mabillon_never_prints(conn) -> None:
    _add(conn, "need 2 more by friday 8:03 PM", label="Deleted messages")
    check_report_text(render_report(conn))
    letter = Labels(RecordNames(conn)).text(request_letter(conn))[0]
    check_report_text(letter)
    assert "([exhibit name 1]: 1), but the exhibit prints" in letter


# ---------------------------------------------------------------- 2. the request letter


@pytest.mark.parametrize("line", ["Meet 7:30?", "7:30", "Petrov: ok"])
@pytest.mark.parametrize("label", ["Exhibit 4", "Leader", "Deleted messages"])
def test_a_part_that_is_not_counted_is_never_silent_in_the_letter(conn, line, label) -> None:
    ex = _add(conn, line, label=label)
    assert len(tally(conn, ex.id).aside) == 1 and not tally(conn, ex.id).missing
    letter = Labels(RecordNames(conn)).text(request_letter(conn))[0]
    check_report_text(letter)
    shown = label if label == "Exhibit 4" else "[exhibit name 1]"
    assert (
        f"1 part of an exhibit is not counted as a quoted message ({shown}: 1), because" in letter
    )
    assert "not located" not in letter


def test_a_part_that_is_not_counted_says_only_what_its_lookup_shows(conn) -> None:
    with conn:
        conn.execute(
            "UPDATE messages SET body = 'ask Petrov about friday, mom said ok' WHERE id ="
            " (SELECT min(id) FROM messages)"
        )
    ex = _add(conn, "Petrov\nzebra 8:03 PM")
    one, none = exhibit_lookups(conn, ex.id, Index.from_db(conn))
    assert one.hits and not none.hits
    n = len(one.hits)
    beside = (
        "Not counted as a quoted message: only a name, a time, or one word printed beside them."
    )
    assert lookup_note(none) == beside
    assert lookup_note(one) == beside + (
        " 1 message holds words from it, so it is marked as may be quoted."
        if n == 1
        else f" {n} messages hold words from it, so they are marked as may be quoted."
    )


def test_an_exhibit_with_no_message_to_search_is_not_called_not_located(tmp_path, conn) -> None:
    c = connect(tmp_path / "empty.db")
    apply_schema(c)
    row = conn.execute("SELECT * FROM sources WHERE id = 'item1'").fetchone()
    with c:
        c.execute(f"INSERT INTO sources VALUES ({', '.join('?' * len(row))})", tuple(row))
    ex = _add(c, "we never talked about this")
    assert not tally(c, ex.id).searched
    text = request_letter(c)
    assert "not located" not in text and "the messages in 1 exhibit were located" in text
    c.close()


def test_an_exhibits_name_cannot_stop_the_report_when_it_is_due_a_search(conn) -> None:
    ex = _add(conn, "need 2 more by friday", label="Deleted messages")
    with conn:
        conn.execute(
            "UPDATE exhibit_excerpts SET matcher_version = '1.0.0' WHERE exhibit_id = ?", (ex.id,)
        )
    check_report_text(render_report(conn))


def _fidelity(conn: sqlite3.Connection, **by_source: str) -> str:
    with conn:
        for sid, f in by_source.items():
            conn.execute("UPDATE sources SET fidelity = ? WHERE id = ?", (f, sid))
    text = request_letter(conn)
    check_report_text(text)
    return text


def test_the_letter_says_what_the_files_are_and_no_more(conn) -> None:
    both = _fidelity(conn, item1="curated_report", item2="curated_report")
    assert "so far includes the files listed below. Each is an examiner-generated report." in both
    assert "not state whether" not in both and "consists of" not in both
    assert "except what has already been produced" in both

    mixed = _fidelity(conn, item1="curated_report", item2="unknown")
    assert "Item 1 is an examiner-generated report. A report of this kind" in mixed
    assert "Item 2 does not state whether everything in the extraction is included." in mixed

    unstated = _fidelity(conn, item1="unknown", item2="unknown")
    assert "examiner chose" not in unstated and "examiner-generated" not in unstated
    assert "Each does not state whether" in unstated

    one = _fidelity(conn, item1="full_extraction", item2="curated_report")
    assert "includes the file listed below. It is an examiner-generated report." in one
    assert "A full extraction was already produced for: item1.xlsx." in one
    assert "Reports produced so far" not in one


def test_the_letter_does_not_report_an_unknown_extraction_type_as_stated(conn) -> None:
    with conn:
        conn.execute("UPDATE sources SET extraction_type = 'unknown' WHERE id = 'item1'")
    text = request_letter(conn)
    assert "Extraction type as reported: [not stated in the report]" in text
    assert "as reported: unknown" not in text


def test_an_exhibit_to_search_again_is_not_counted_in_the_letter(conn) -> None:
    ex = _add(conn, "we never talked about this")
    assert "1 of 1 quoted message not located" in request_letter(conn)
    with conn:
        conn.execute(
            "UPDATE exhibit_excerpts SET matcher_version = '1.0.0' WHERE exhibit_id = ?", (ex.id,)
        )
    text = request_letter(conn)
    assert "not located" not in text
    assert "does not say whether the messages in 1 exhibit were located" in text
    assert "Exhibit 4" not in text  # a name such as "Deleted messages" would stop the report


def test_a_case_with_no_phone_file_is_not_called_a_full_extraction(tmp_path) -> None:
    db = tmp_path / "case.db"
    c = connect(db)
    apply_schema(c)
    assert request_letter(c) is None and "full extraction" not in letter_body(c)
    c.close()
    page = _get(_app(db), "/request-letter")
    assert "No phone files yet" in page.text
    assert "No request letter needed" not in page.text and "as a full extraction" not in page.text


# ---------------------------------------------------------------- 3. related threads


def test_no_related_thread_says_what_that_leaves_out(conn, db) -> None:
    """5551234 also has a conversation on the other phone, which shares only that account."""
    ex = _add(conn, "need 2 more by friday")
    (m,) = load_matches(conn, load_excerpts(conn, ex.id)[0].id)
    other = conn.execute(
        "SELECT COUNT(*) FROM accounts WHERE identifier = '5551234' AND source_id = 'item2'"
    ).fetchone()[0]
    page = _get(_app(db), "/exhibit/match", id=m.id)
    assert other and NO_RELATED in page.text and NO_RELATED in render_report(conn)
    assert "No other thread shares" not in page.text + render_report(conn)
    assert "A thread elsewhere that shares only one is not listed." in NO_RELATED


def _link(conn: sqlite3.Connection, *identifiers: str) -> None:
    """An expert confirms these accounts, on both phones, as Dana Reyes."""
    marks = ",".join("?" * len(identifiers))
    accounts = conn.execute(
        f"SELECT id FROM accounts WHERE identifier IN ({marks}) ORDER BY id",  # noqa: S608
        identifiers,
    ).fetchall()
    with conn:
        conn.execute("INSERT INTO persons VALUES ('person:subject-2', 'Dana Reyes', ?)", (EXPERT,))
        for (account,) in accounts:
            conn.execute("DELETE FROM identity_links WHERE account_id = ?", (account,))
            conn.execute(
                "INSERT INTO identity_links (id, person_id, account_id, status, tier,"
                " basis, decided_by) VALUES (?, 'person:subject-2', ?, 'confirmed', 'confirmed',"
                " 'test', ?)",
                (f"link:{account}", account, EXPERT),
            )


THREAD = "thr:item1:Telegram:7"  # the phone's owner (7001001) and 5551234


def _related(conn: sqlite3.Connection) -> dict[str, tuple[str, ...]]:
    return {r.thread.id: r.shared for r in related_threads(conn, THREAD, None, None)}


def test_a_confirmed_owner_does_not_relate_every_thread_on_the_phone(conn) -> None:
    assert _related(conn) == {}
    own = [
        r[0] for r in conn.execute("SELECT identifier FROM accounts WHERE device_id='dev:item1'")
    ]
    _link(conn, *own)
    assert _related(conn) == {}


def test_one_account_and_the_person_behind_it_are_one_identifier(conn) -> None:
    _link(conn, "5551234")
    assert _related(conn) == {}  # the thread on the other phone shares only that account


def test_a_person_named_by_two_accounts_relates_two_threads(conn) -> None:
    _link(conn, "7001001", "7001002")
    assert _related(conn) == {"thr:item2:Telegram:7": ("person:Dana Reyes", "tel:5551234")}


def test_a_shared_person_is_named_and_never_by_an_id(conn, db) -> None:
    _link(conn, "7001001", "7001002")
    ex = _add(conn, "need 2 more by friday")
    (m,) = load_matches(conn, load_excerpts(conn, ex.id)[0].id)
    said = re.findall(r"Shares (.*?)\.</", render_report(conn))
    assert any("Dana Reyes" in s for s in said) and "person:" not in "".join(said)
    page = _words(_get(_app(db), "/exhibit/match", id=m.id).text)
    (said,) = re.findall(r"Matched on (.*?)\.", page)
    assert "Dana Reyes" in said and "person:" not in page


# ---------------------------------------------------------------- 4. a missing case file


def test_connect_existing_never_makes_a_file(tmp_path, db) -> None:
    gone = tmp_path / "gone" / "case.db"
    for path in (gone, tmp_path / "other.db"):
        with pytest.raises(CaseFileMissing, match="is not in"):
            connect_existing(path)
        assert not path.exists()
    connect_existing(db).close()
    connect_existing(":memory:").close()


def _requests(app: App) -> dict[str, Request]:
    post = {"token": app.token}
    return {
        "a page": Request("GET", "/claims", {}, dict(HOST)),
        "Cases": Request("GET", "/cases", {}, dict(HOST)),
        "a decision": Request("POST", "/redecide", {}, dict(HOST), dict(post)),
        "a backup": Request("POST", "/case/backup", {}, dict(HOST), dict(post)),
        "opening it": Request("POST", "/case/open", {}, dict(HOST), dict(post)),
    }


@pytest.mark.parametrize("what", ["a page", "Cases", "a decision", "a backup", "opening it"])
def test_a_missing_case_file_closes_the_case_and_is_not_replaced(db, what: str) -> None:
    app = _app(db)
    assert app.case is not None
    moved = db.rename(db.with_name("moved.db"))
    resp = app.handle(_requests(app)[what])
    said = resp.text if resp.status == 200 else _get(app, "/cases").text
    assert app.case is None and not db.exists()
    assert "case.db is not in" in said and "changed outside" not in said
    moved.rename(db)  # put back: it opens, its log whole
    resp = app.handle(_requests(app)["opening it"])
    assert app.case is not None and _get(app, "/").status == 200
    c = connect(db)
    assert audit_log.verify_chain(c)
    c.close()


@pytest.mark.parametrize("name", ["Deleted texts", "US v. Leader", "Leader"])
@pytest.mark.parametrize("gone", ["folder", "file"])
@pytest.mark.parametrize("asked", ["/setup", "/cases"])
def test_a_missing_case_with_a_name_mabillon_never_prints_says_why_it_closed(
    tmp_path, name, gone, asked
) -> None:
    app = App(home=tmp_path / "cases", port=8765, model_check=None)
    for path, fields in (("/expert", {"name": "Test Expert"}), ("/case/new", {"name": name})):
        app.handle(Request("POST", path, {}, dict(HOST), {"token": app.token} | fields))
    case = app.case
    assert case is not None
    (case.folder if gone == "folder" else case.db).rename(tmp_path / "unplugged")
    page = _get(app, asked)
    assert app.case is None and str(case.folder) in page.text  # where to put it back
    said = _words(page.text)
    if asked == "/cases":
        assert page.status == 200 and "Case closed: case.db is not in" in said
    else:  # a page of its own says it
        assert page.status == 404 and f"Case {gone} not found" in said
        assert "Nothing was changed. The case is closed until" in said


def test_an_upload_to_a_missing_case_makes_nothing(db) -> None:
    app = _app(db)
    db.unlink()
    before = sorted(db.parent.iterdir())
    resp = app.handle_upload(Request("POST", "/case/import", {}, dict(HOST)), io.BytesIO(b"x"), 1)
    assert resp.status == 303 and app.case is None
    assert sorted(db.parent.iterdir()) == before


# ---------------------------------------------------------------- 5. an unexpected error


def test_the_error_page_does_not_say_nothing_changed() -> None:
    from ui.server import _UNEXPECTED_PAGE

    assert "Nothing in the case changed" not in _UNEXPECTED_PAGE
    assert "check whether it was saved" in _UNEXPECTED_PAGE


# ---------------------------------------------------------------- an encrypted case that is gone


def test_an_encrypted_case_whose_folder_is_gone_is_locked_and_keeps_its_recovery_key(
    tmp_path,
) -> None:
    app = App(home=tmp_path / "cases", port=8765, model_check=None)
    form = {"name": "Synthetic", "encrypt": "1", "passphrase": PASS, "passphrase2": PASS}
    for path, fields in (("/expert", {"name": "Test Expert"}), ("/case/new", form)):
        app.handle(Request("POST", path, {}, dict(HOST), {"token": app.token} | fields))
    assert app.recovery is not None and app.case is not None
    case, key = app.case, app.recovery[1]
    away = case.folder.rename(tmp_path / "unplugged")
    assert _get(app, "/setup").status == 404 and app.case is None
    away.rename(case.folder)  # plugged in again
    assert protect.is_locked(case)
    encryption.unlock(case.db, PASS)
    app.open_case(case)
    assert key in _get(app, "/setup").text


# ---------------------------------------------------------------- a number cut short


@pytest.mark.parametrize(
    ("quoted", "held"),
    [
        ("grab 2", "grab 2.5 kilos"),
        ("grab 2... by friday", "grab 2.5 kilos by friday"),
        ("bring me 1", "bring me 1,500"),
        ("be here at 5", "be here at 5:30"),
        ("we want 1", "we want 1/2 kilo"),
        ("he took 50", "he took 50% of it"),
        ("he took 50", "he took 50 % of it"),
        ("500 to the lot", "bring $500 to the lot"),
        ("he will pay 500", "he will pay 500€ now"),
        ("5 now ok", "-5 now ok"),
        ("5 now ok", "\u20135 now ok"),
        ("nuzhno 2", "нужно 2,5 кило"),
        ("have 2", "have 2 1/2"),
        ("have 2", "have 2 ½ kilos"),
        ("have, 2", "have 2 1/2 ok"),
        ("1/2 kilos of it", "2 1/2 kilos of it"),
        ("6 kilos", "bring 5\u20136 kilos"),
        ("6 kilos", "bring 5-6 kilos"),
        ("6 kilos", "2 1/2-6 kilos"),
        ("bring $5", "bring $5-$10"),
        ("call 555", "call 555-1234 now"),
        ("1234 now", "call 555-1234 now"),
        ("moved 12", "moved 12-25-2026"),
        ("he owes 20", "he owes 20\u00a0000"),
        ("he owes 20", "he owes 20\u202f000 now"),
        ("000 by monday", "20\u202f000 by monday"),
        ("he paid 5", "he paid 5'000"),
        ("he paid 5", "he paid 5\u2019000 now"),
        ("grab 2", "grab 2\uff0e5 kilos"),
        ("grab 2", "grab 2\u200b.5 kilos"),
        ("he is 5", "he is 5\u203210"),
        ("500 to the lot", "bring \uff04500 to the lot"),
        ("he took 50", "he took 50\uff05 of it"),
        ("500 to the lot", "bring $ 500 to the lot"),
        ("500 to the lot", "bring \u20ac\u00a0500 to the lot"),
        ("1 kilo ok", "bring ½-1 kilo ok"),
        ("we want ½", "we want ½-1 kilo"),
        ("6 pm ok yes", "5-6 pm ok yes"),
        ("He Owes 20", "he owes 20\u202f000"),
        ("we want about 2", "we want about 2 1/2 kilos"),
        ("500 for the car: call me now", "$500 for the car: call me now"),
        ("he owes 5", "he owes 5$ 20 now"),
        ("we want 2", "we want 2 3/5 kilos"),
        ("we want 2", "we want 2 1/16 oz"),
        ("we want 2", "we want 2  1/2"),
        ("500 to the lot", "bring $  500 to the lot"),
        ("he took 50", "he took 50 \t% of it"),
        ("we want about 2", "we want about 2 1/2 thousand"),
        ("he is 5", "he is 5`10"),
        ("he is 5", "he is 5\u00b410 tall"),
        ("he owes 1,500", "he owes 1,500.50 now"),
        ("he owes 1", "he owes 1.500,50 now"),
        ("he owes 1,50", "he owes 1,50,000 now"),
        ("he owes 1", "he owes 1,50,000 now"),
        ("born 12", "born 12.25.2001"),
        ("нужно около 2", "нужно около 2 1/2 кило"),
        ("приеду на 2", "приеду на 2 1/2 часа"),
        ("nuzhno okolo 2", "нужно около 2 1/2 кг"),
        ("he took \u0665\u0660", "he took \u0665\u0660\u066a of it"),
        ("we want 1,500", "we want 1,500 ½ pills"),
        ("we want 1,500", "we want 1,500 1/2 pills"),
        ("we want 2", "we want 2 3/5 thousand"),
        ("he took about 2", "he took about 2 1/2% of it"),
        ("paid \u0662", "paid \u0662\u066b\u0665 now"),
        ("20 now ok", "he owes 5 $20 now ok"),
        ("I owe 900-1200", "I owe 900-1200.50"),
        ("bring $500-1000", "bring $500-1000.50"),
        ("bring $500-1000", "bring $500-1000.5"),
        ("bring 500-1000", "bring 500-1000,50 euros"),
        ("send 0", "send 0,0345 btc"),
        ("send 1", "send 1,2345 btc"),
        ("pay 1234", "pay 1234,567 kg"),
        ("fetch 2", "fetch 2,5/3,5 kilos"),
    ],
)
def test_words_that_cut_a_number_short_are_not_found(conn, quoted, held) -> None:
    _say(conn, held)
    ex = _add(conn, quoted)
    index = Index.from_db(conn)
    assert not find(quoted, index).found and not find_every(quoted, index).found
    (lk,) = exhibit_lookups(conn, ex.id, index)
    assert (lk.found, lk.loose) == (0, 0) and not lk.places
    assert "Exhibit 4: 1 of 1 quoted message not located" in request_letter(conn)
    if "..." not in quoted and "½" not in quoted:
        assert (lk.near, len(lk.hits), lk.before) == (1, 1, "")
        assert "with other symbols or numbers are in 1 message" in lookup_note(lk)
        assert "with other symbols or numbers are in 1 message" in exhibit_section(conn, ex)


@pytest.mark.parametrize(
    ("quoted", "held"),
    [
        ("grab 2", "grab 2. ok"),
        ("grab 2", "grab 2, ok"),
        ("grab 2", "grab 2.5, no: grab 2"),
        ("$500 to the lot", "bring $500 to the lot"),
        ("grab 2.5", "grab 2.5 kilos"),
        ("6 pm ok yes", "5 - 6 pm ok yes"),
        ("room 12", "room 12-B"),
        ("have 2 1/2", "have 2 1/2 kilos"),
        ("have 2 ½", "have 2 ½ kilos"),
        ("bring 5-6 kilos", "bring 5\u20136 kilos now"),
        ("call 555-1234", "call 555-1234 now"),
        ("moved 2026-12-25", "moved 2026-12-25 ok"),
        ("he owes 20 000", "he owes 20\u00a0000 now"),
        ("he paid 5'000", "he paid 5\u2019000 now"),
        ("table 5", "table 5\n1/2 kilo"),
        ("table 5", "table 5\u00a0now"),
        ("open at 8:30", "open at 8:30 1/2/2026"),
        ("room 5", "room 5 12/25"),
        ("be here at 8", "be here at 8 3/16"),
        ("be here at 8", "be here At 8 1/4"),
        ("20 back", "he paid 500 $ 20 back"),
        ("$ 20 back", "he paid 500 $ 20 back"),
        ("he paid 500", "he paid 500 $ 20 back"),
        ("$ 200 for gas", "he paid 500\n$ 200 for gas"),
        ("he paid 500", "he paid 500\n$ 200 for gas"),
        ("5 more minutes", "ok ,5 more minutes"),
        ("be here @ 8", "be here @ 8 1/4"),
        ("be here @8", "be here @8 1/4"),
        ("be here at 8", "be here at  8 1/4"),
        ("be here at 8", "be here at 8 1/4 in the morning"),
        ("be here at 8", "be here at 8\u20142 cars are coming"),
        ("table 5", "table 5\n\n½ kilo"),
        ("table 5", "table 5\u20281/2 kilo of it"),
        ("be here at 5pm", "be here at 5pm.2 of us are coming"),
        ("2 of us are coming", "be here at 5pm.2 of us are coming"),
        ("be here at 5:30", "be here at 5:30,2 of us are coming"),
        ("bring 2kg", "bring 2kg,3kg of flour"),
        ("see you monday 8", "see you monday 8 1/4"),
        ("приди в 8", "приди в 8 1/2"),
        ("5pm at the lot", "meet tmrw -5pm at the lot"),
        ("5:30 at the lot", "meet tmrw \u20135:30 at the lot"),
        ("5 kilos of flour", "list:\n-5 kilos of flour\n-6 bags"),
        ("5 kilos of flour", "-5 kilos of flour\n-6 bags"),
        ("6 bags of flour", "get:\n -5 kilos of rice\n -6 bags of flour"),
        ("5 kilos of rice", "-5 kilos of rice\n\n-6 bags of flour"),
        ("see you 12/25", "see you 12/25,2 of us are coming"),
        ("be here at 5:30", "be here at 5:30.2 of us are coming"),
        ("bring 2", "bring 2,3,4 or 5"),
        ("4 or 5", "bring 2,3,4 or 5"),
        ("call 212-555-0199", "call 212-555-0199,212-555-0133"),
        ("call 555-1234", "call 555-1234.2 of us are here"),
        ("call 555-1234", "call 555-1234 1/2 hour before you come"),
        ("1/2 hour before", "call 555-1234 1/2 hour before you come"),
        ("call 5551234", "call 5551234,5559876"),
        ("the code is 4821", "the code is 4821,3390 is old"),
        ("call 5551234", "call 5551234,12/25 is fine"),
        ("moved 2026-12-25", "moved 2026-12-25,2 of us are here"),
        ("bring 1,500", "bring 1,500,2 of us are coming"),
        ("be here around 8", "be here around 8 1/4 ok"),
        ("be here til 8", "be here til 8 1/4 ok"),
        ("tomorrow: call me now", "$500 for the car: call me now"),
        ("$ 500 to the lot", "bring $ 500 to the lot"),
        ("we want ½-1 kilo", "we want ½-1 kilo now"),
        ("grab 2\uff0e5", "grab 2.5 kilos"),
        ("6 kilos", "5-6 kilos, no: 6 kilos"),
        ("we meet at 8", "we meet at 8 pm"),
        ("nuzhno 2", "нужно 2 кило"),
        ("got it... .5 grams", "got it... .5 grams"),
        ("ok. . .5 grams now", "ok. . .5 grams now"),
        ("got it ... .5 grams", "got it, he said, .5 grams"),
    ],
)
def test_a_whole_number_at_either_end_is_found(conn, quoted, held) -> None:
    _say(conn, held)
    index = Index.from_db(conn)
    assert find(quoted, index).total == find_every(quoted, index).total == 1


@pytest.mark.parametrize("before", ["", "$", "€ ", "-", "-$", "$  ", "\uff04", "$\u200e"])
@pytest.mark.parametrize("after", ["", "%", " %", "€", " €", "  \u200f€", "\uff05"])
@pytest.mark.parametrize("glue", ["for ", "for,", "for:", "for\n"])
def test_no_cut_of_any_written_number_is_found(before, after, glue) -> None:
    """Every number form with every sign: found whole, and never by a piece of it."""
    forms = {
        "2.5": "2 5",
        "1,500": "1 500",
        "8:30": "8 30",
        "5-6": "5 6",
        "5\u20136": "5 6",
        "5'000": "5 000",
        "20\u202f000": "20 000",
        "2 1/2": "2 1/2",
        "2  ½": "2 ½",
        "2½-3": "2½ 3",
        "555-1234": "555 1234",
    }
    for form, pieces in forms.items():
        number = before + form + after
        index = _index(f"ask him{glue}{number} ok now")
        assert find(f"him{glue}{number} ok", index).total == 1, number
        first, last = pieces.split(" ", 1)
        cuts = [f"him{glue}{before}{first}", f"{last}{after} ok now"]
        dash_only = before == "-" and (form == "8:30" or glue == "for\n")  # "-8:30", a list's line
        if before and not dash_only:
            cuts.append(f"{form}{after} ok now")
        if after:
            cuts.append(f"him{glue}{before}{form}")
        for quote in cuts:
            assert not find(quote, index).found, (quote, number)
            assert not find_every(quote, index).found, (quote, number)


@pytest.mark.parametrize(
    ("quoted", "held", "whole"),
    [
        ("table 5", "table 5 200 people", False),  # it may be one number, so it counts as one
        ("200 people", "table 5 200 people", False),
        ("500 to the lot", "bring $1 500 to the lot", False),
        ("500 to the lot", "bring 1  500 to the lot", False),
        ("500.50 to the lot", "bring 1 500.50 to the lot", False),
        ("bring 1 500", "bring 1 500 000 to the lot", False),
        ("500 000 to the lot", "bring 1 500 000 to the lot", False),
        ("1 500 to the lot", "bring 1 500 to the lot", True),
        ("500 to the lot", "bring 1\n500 to the lot", True),
        ("500 to the lot", "see you 12/25 500 to the lot", True),
        ("500 to the lot", "room 2026 500 to the lot", True),
        ("50 to the lot", "table 5 50 to the lot", True),
        ("5000 to the lot", "table 5 5000 to the lot", True),
        ("555 010 2233", "ring +1 555 010 2233 now", True),
        ("151/23456789", "ring +49 151/23456789 now", True),
        ("555-010-2233", "ring +1 555-010-2233 now", True),
        ("500,000 people", "table 5 500,000 people", True),
    ],
)
def test_a_number_with_a_space_in_it_is_not_cut(quoted, held, whole) -> None:
    index = Index([Body("0", "s", "0", held)])
    assert bool(find(quoted, index).found) == bool(find_every(quoted, index).found) == whole
    assert set(find_every(quoted, index).cut) == (set() if whole else {"0"})


@pytest.mark.parametrize(
    ("number", "said"),
    [
        ("+34 612 345 678", "612 345 678"),
        ("+7 916 123 45 67", "916 123 45 67"),
        ("8 800 555 000", "800 555 000"),
        ("0 800 123 456", "800 123 456"),
        ("0151/23456789", "23456789"),
        ("+91-9876543210", "9876543210"),
        ("+91-98765 43210", "98765 43210"),
        ("+44-7700-900123", "7700-900123"),
        ("+1-555-010-2233", "555-010-2233"),
        ("+1-555-010-2233", "1-555-010-2233"),
        ("1-555-010-2233", "010-2233"),
        ("+1.555.010.2233", "555.010.2233"),
        ("06.12.34.56.78", "12.34.56.78"),
        ("(684)-566-8025", "566-8025"),
        ("+44 (020).7946 0958", "7946 0958"),
        ("$50 612 345 678", "612 345 678"),
    ],
)
@pytest.mark.parametrize("after", [" now", ": call me now", " 24 hours", " 5 mins"])
def test_a_long_number_is_found_without_its_first_groups(number, said, after) -> None:
    """As before this change, also with the spaces that a phone puts in, which hold a line."""
    for gap in (" ", "\u00a0", "\u202f"):
        held = "call " + number.replace(" ", gap) + after
        index = Index([Body("0", "s", "0", held)])
        for quote in (said + after, said.replace(" ", gap) + after):
            assert find(quote, index).total == 1, (quote, held)
            assert find_every(quote, index).total == 1, (quote, held)
        assert not cuts(held, held.index(said.replace(" ", gap)), len(held)), held  # the tracer too


@pytest.mark.parametrize(
    ("quoted", "held"),
    [
        ("call 555-010-2233", "call 555-010-2233-15 now"),
        ("call 612 345 678", "call 612 345 678 500 euros"),
        ("call 06.12.34.56", "call 06.12.34.56.78"),
    ],
)
def test_a_long_number_is_found_without_its_last_groups(quoted, held) -> None:
    index = Index([Body("0", "s", "0", held)])
    assert find(quoted, index).total == find_every(quoted, index).total == 1
    assert not cuts(held, 0, len(quoted))


def test_a_long_line_with_many_numbers_is_looked_up_in_time() -> None:
    """In line with its length: 40,000 characters took 20 s when every number read all the text."""
    message = ", ".join(f"{i} bags for him" for i in range(2500)) + ", call me now"
    index = Index([Body("0", "s", "0", message)])
    began = time.perf_counter()
    for k in range(40):
        find_every(f"{k}) bags for him, call me now", index)
    assert time.perf_counter() - began < 6


@pytest.mark.parametrize(
    ("quoted", "held"),
    [
        ("000 000 now", "send 20 000 000 now"),
        ("500 000 000 now", "send 2 500 000 000 now"),
        ("345 678 kg now", "send 12 345 678 kg now"),
        ("345 678,50 now", "send 12 345 678,50 now"),
        ("500 000.50 now", "send 1 500 000.50 now"),
        ("send 1 500 000", "send 1 500 000.50 now"),
        ("send $1234567", "send $1234567.50 now"),
        ("500 now", "send +1 500 now"),
        ("5551234 now", "send $5551234 now"),
        ("345 678 now", "call +34 612 345 678 now"),  # six digits do not say which number it is
    ],
)
def test_an_amount_of_any_length_is_not_cut(quoted, held) -> None:
    index = Index([Body("0", "s", "0", held)])
    assert not find(quoted, index).found and not find_every(quoted, index).found
    at = held.index(quoted)
    assert cuts(held, at, at + len(quoted))


@pytest.mark.parametrize(
    ("line", "held", "beside"),
    [
        ("2) call me", "call me", "after 5 call me"),
        ("2) call me", "call me", "it's 2:30 call me"),
        ("2) on my way", "on my way", "leaving at 5 on my way"),
        ("Petrov: 2) call me", "call me", "after 5 call me"),
        ("2 - call me", "call me", "after 5 call me"),
        ("2) kids are asleep", "kids are asleep", "3 kids are asleep"),
        ("1. H4S: over 55?", "H4S: over 55?", "at Store 2.\nH4S: over 60?"),
        ("1. 4 GB: up to 4 GB", "4 GB: up to 4 GB", "ok"),
        ("+1 555 010 2233: minutes away", "minutes away", "10 minutes away"),
        ("+1 555 010 2233: minutes away", "minutes away", "10) minutes away"),
        ("2) ... call me", "call me", "after 5 call me"),
    ],
)
def test_a_lists_number_is_not_one_inside_a_message(conn, line, held, beside) -> None:
    index = Index([Body("0", "s", "0", held), Body("1", "s", "1", beside)])
    assert "0" in [f.record_id for f in find(line, index).found]
    assert "0" in [f.record_id for f in find_every(line, index).found]
    _say(conn, held, beside)
    assert look_up(conn, line, 1, Index.from_db(conn)).found >= 1
    _add(conn, line)
    assert "quoted message not located" not in request_letter(conn)


@pytest.mark.parametrize(
    ("line", "held"),
    [
        ("3) call me now", "4) call me now"),
        ("3) call me now", "ok\n4) call me now"),
        ("500: call me now", "he owes 500.50: call me now"),
        ("500 - call me now", "he owes 700 \u2014 call me now"),
        ("1. Petrov: call me now", "2. Petrov: call me now"),
    ],
)
def test_a_number_that_opens_a_line_or_has_its_mark_is_another(line, held) -> None:
    index = Index([Body("0", "s", "0", "call me now"), Body("1", "s", "1", held)])
    assert not find(line, index).found and not find_every(line, index).found
    assert set(find_every(line, index).cut) == {"1"}


def test_a_refused_line_is_not_found_by_its_last_words_in_another_message(conn) -> None:
    _say(conn, "$500 for the car: call me now", "ok call me now")
    line = "500 for the car: call me now"
    index = Index.from_db(conn)
    assert not find(line, index).found and not find_every(line, index).found
    section = exhibit_section(conn, _add(conn, line))
    assert "0 of 1 quoted message found" in section
    assert "are in 1 message. Check" in section and "$500 for the car" in section
    assert "ok call me now" not in section
    assert "1 of 1 quoted message not located" in request_letter(conn)


@pytest.mark.parametrize(
    ("line", "held"),
    [
        *(
            (f"owe him 500{mark}call now", (f"owe him {number}{mark}call now",))
            for mark in (": ", " - ", " \u2013 ", ") ", "] ", "| ")
            for number in ("500.50", "500,50", "-500", "1,500", "2 500", "$500", "500%", "500k")
        ),
        ("owe him 2: call now", ("owe him 2 1/2: call now",)),
        ("owe him 500: call now", ("owe him 500.50, call now",)),
        ("owe him 500: call now", ("owe him 900: call now",)),
        ("$500 for the car: call me now", ("\u20ac500 for the car: call me now",)),
        ("500 for the car: call me now", ("$500 for the car: call me now", "ok call me now")),
        ("Petrov: owe him 500", ("Petrov: owe him $500", "owe him 500")),
        ("owe him 5.50: call now", ("owe him 550: call now",)),
        ("owe him 5-6: call now", ("owe him 56: call now",)),
        ("owe him 15: call now", ("owe him 5: call now",)),
        ("$500: call me now", ("\u20ac500: call me now",)),
        ("$500: call me now", ("$900: call me now",)),
        *(
            (f"{mine}{mark}{words}", (f"{theirs}{mark}{words}",))
            for mark in (": ", " - ", ") ")
            for mine, theirs, words in (
                ("owe him -500", "owe him 500", "call now"),
                ("owe him 50%", "owe him 50", "call now"),
                ("owe him 5.50", "owe him 550", "call now"),
                ("owe him -$500", "owe him $500", "call now"),
                ("-$500", "$500", "call me now"),
                ("нужно -500", "nuzhno 500", "pozvoni seychas"),
            )
        ),
        # a number with spaces in it, of which the line has the last digits
        *(
            pair
            for mark in (": ", " - ", " \u2013 ", " \u2014 ", ") ", "] ", "| ", "> ")
            for pair in (
                (f"500{mark}call me now", (f"1 500{mark}call me now",)),
                (f"Petrov: 500{mark}call me now", (f"1 500{mark}call me now",)),
            )
        ),
        # a list's number may be the message's own, and a number set differently is another one
        ("3) call me now", ("4) call me now",)),
        ("owe him 1500: call now", ("owe him 1,500: call now",)),
        ("owe him 5 \u20ac: call now", ("owe him \u20ac5: call now",)),
        # the number stands in front of the second mark only
        ("he owes - 900: call me now", ("he owes - 500: call me now",)),
        ("Petrov: 900 - call me", ("Petrov: 500 - call me",)),
        ("owe him 500 ... for it: call now", ("owe him 500.50 ok for it: call now",)),
        ("nuzhno 500: pozvoni seychas", ("нужно 500.50: pozvoni seychas",)),
        ("нужно 500: call now", ("nuzhno 500.50: call now",)),
        ("owe him 500: call now 8:03 PM", ("owe him 500.50: call now",)),
    ],
)
def test_the_last_words_are_no_match_where_the_line_has_another_number(conn, line, held) -> None:
    held = tuple(t.replace("2 500", "2\u00a0500") for t in held)
    _say(conn, *held)
    index = Index.from_db(conn)
    assert not find(line, index).found and not find_every(line, index, times=True).found
    lk = look_up(conn, line, 1, index)
    assert (lk.found, lk.loose, lk.near) == (0, 0, 1)
    lk = look_up(conn, line.removesuffix(" 8:03 PM"), 1, index, whole=True)
    assert (lk.found, lk.loose) == (0, 0) and "Found in" not in lookup_note(lk)
    section = exhibit_section(conn, _add(conn, line))
    assert "0 of 1 quoted message found" in section
    assert "same words with other symbols or numbers are in 1 message. Check" in section
    assert "1 of 1 quoted message not located" in request_letter(conn)


@pytest.mark.parametrize(
    ("line", "held"),
    [
        ("Petrov: owe him 500", ("owe him 500",)),
        ("Petrov 3/14/2026: owe him 500", ("owe him 500", "owe him 500.50")),
        ("Exhibit 3: call me now", ("call me now",)),
        ("3) call me now", ("4) call me later", "call me now")),
        ("owe him 500: call now", ("owe him 500: call now", "owe him 500.50: call now")),
        ("owe him: call now", ("owe her 500: call now",)),
    ],
)
def test_the_last_words_still_match_where_no_message_has_another_number(conn, line, held) -> None:
    _say(conn, *held)
    index = Index.from_db(conn)
    assert find(line, index).total == 1 and len(find_every(line, index).found) == 1


@pytest.mark.parametrize(
    ("line", "held", "found"),
    [
        ("3) call me now", ("13) call me now", "call me now"), set()),
        ("3) call me now", ("3.5) call me now", "call me now"), set()),
        ("Petrov: bring 5 now", ("Petrov: bring 15 now", "bring 5 now"), set()),
        ("Petrov: bring 5 now", ("Petrov: bring 5.5 now", "bring 5 now"), set()),
        ("owe him 5: call me now", ("owe him 15: call me now", "call me now"), set()),
        # another label, pasted in a message, and the message's own time
        ("Petrov 8:03 PM: call me now", ("Petrov 8:14 PM: call me now", "call me now"), {0, 1}),
        ("Petrov 3/14/2026, 8:03 PM: bring 5", ("Petrov 3/15/2026, 8:03 PM: bring 5",), {0}),
        ("Petrov 8:03 PM: bring 5 now", ("Petrov 8:03 PM: bring 5.5 now", "bring 5 now"), set()),
        ("see you at 8:03 PM: call me now", ("see you at 8:14 PM: call me now",), set()),
        # numbers are compared as written, not by what they are worth or look like
        ("он должен 500к: позвони мне", ("он должен 500k, позвони мне",), set()),
        ("он должен 500к: позвони мне", ("он должен 900k, позвони мне",), set()),
        ("owe him 5.50: call now", ("owe him 550: call now",), set()),
        ("owe him 5.50: call now", ("owe him 5,50, call now",), set()),
        ("owe him 5.50: call now", ("owe him 5.50, call now",), {0}),
        ("owe him 1,500: call now", ("owe him 1500: call now",), set()),
        ("owe him 5-6: call now", ("owe him 56: call now",), set()),
        ("he left at 8.30: call now", ("he left at 8:30: call now",), set()),
        ("ask 555-1234: call now", ("ask 5551234: call now",), set()),
        ("$500: call me now", ("\u20ac500: call me now",), set()),
        ("$500: call me now", ("$900: call me now",), set()),
        ("$500: call me now", ("$500 call me now",), {0}),
        ("$500: call me now", ("call me now",), {0}),
        ("500 $: call me now", ("$500: call me now",), set()),
        ("he owes \u20ac 5: call me now", ("he owes \u20ac5, call me now",), {0}),
        # numbers side by side are one
        ("he owes 20 000: call me now", ("he owes 20000: call me now", "call me now"), set()),
        ("he owes 5 - 6: call me now", ("he owes 5-7: call me now", "call me now"), set()),
        (": bring 500 now", ("bring 500 now", "bring 900 now"), {0}),  # a mark is no word
        # a quotation mark is nothing of the message's
        ('"bring 500" (8:03 PM)', ("bring 500", "bring 900"), {0}),
        ("3/14/2026 500: call me now", ("3/14/2026 900: call me now", "call me now"), set()),
        ("3/14/2026 8:14: call me now", ("3/14/2026 8:15: call me now",), {0}),
        # a message without the "3)" is no other line, whatever number it starts with
        ("3) 437193 is your code", ("437193 is your code", "892734 is your code"), {0}),
        ("3) 437193 is your code", ("437193 is your code", "4) 437193 is your code"), set()),
        # no word in the line but its numbers
        ("3) 555 010 2233", ("555 010 2233", "9 555 010 4455"), {0}),
    ],
)
def test_another_number_anywhere_in_the_line_refuses_the_last_words(line, held, found) -> None:
    index = Index([Body(str(i), "s", str(i), text) for i, text in enumerate(held)])
    assert {int(f.record_id) for f in find_every(line, index, times=True).found} == found
    assert {int(f.record_id) for f in find(line, index).found} == found


def test_no_number_written_otherwise_leaves_the_last_words_found() -> None:
    """Every front with every mark and every change of its number, both ways: only the line itself,
    or a message that holds nothing of the front, leaves the words after the mark found."""
    fronts = ("{}", "owe him {}", "Petrov {}", "Petrov: {}", "Petrov 8:03 PM: {}", "{} for the car")
    marks = (": ", ") ", "] ", "> ", "| ", " - ", " \u2013 ", " \u2014 ")
    numbers = (
        "500 900 -500 +500 500.50 500,50 5.50 5,50 550 1,500 1500 1.500 $500 \u20ac500 500$ 500%"
        " 500k 500th 5:30 5-6 5/6 2\u00bd 2"
    ).split() + ["2 1/2", "1 500", "5 6"]
    for front, mark in product(fronts, marks):
        # "Petrov 5:30: ..." is a printed label's time, which is never compared
        said = [n for n in numbers if n != "5:30" or " him " in front or " for " in front]
        lines = {n: front.format(n) + mark + "call me now" for n in said}
        for n, line in lines.items():
            others = {m: x for m, x in lines.items() if m != n}
            short = Body("short", "s", "short", "call me now")
            index = Index([short, *(Body(m, "s", m, x) for m, x in others.items())])
            every = find_every(line, index, times=True)
            assert not every.found and set(every.cut) == set(others), line
            assert not find(line, index).found, line
            index = Index([Body("same", "s", "same", line), short])
            assert [f.record_id for f in find(line, index).found] == ["same"], line
            assert find_every(line, Index([short]), times=True).total == 1, line


@pytest.mark.parametrize(
    ("quoted", "held"),
    [
        ("Petrov: 500 to the lot", "$500 to the lot"),
        ("Boris: nuzhno 2", "нужно 2,5 кило"),
    ],
)
def test_a_document_quote_with_a_label_still_marks_the_message(conn, quoted, held) -> None:
    _say(conn, held)
    lk = look_up(conn, quoted, 1, Index.from_db(conn), whole=True)
    assert (lk.found, lk.loose, lk.near, lk.cut_part, len(lk.hits)) == (0, 0, 0, 1, 1)
    assert not lk.places
    assert lookup_note(lk) == (
        "The whole quote was not found. Only the words after a colon or dash, with other symbols "
        "or numbers, are in 1 message, so it is not placed and it is marked as may be quoted."
    )


def test_a_quote_with_only_a_quotation_mark_in_front_has_no_label(conn) -> None:
    """Nothing says "after a colon or dash" of a quote that has neither."""
    _say(conn, "нужно 2,5")
    lk = look_up(conn, "'nuzhno 2'.", 1, Index.from_db(conn), whole=True)
    assert (lk.found, lk.near, lk.cut_part, lk.before) == (0, 1, 0, "")
    assert "colon" not in lookup_note(lk) and "with other symbols or numbers" in lookup_note(lk)


def test_a_document_quote_found_by_its_last_words_says_what_else_holds_them(conn) -> None:
    _say(conn, "500 to the lot", "$500 to the lot")
    lk = look_up(conn, "Petrov: 500 to the lot", 1, Index.from_db(conn), whole=True)
    assert (lk.found, lk.cut_part, len(lk.hits), lk.part) == (1, 1, 2, True)
    assert lookup_note(lk) == (
        "The whole quote was not found. Only the words after a colon or dash were found, in 1 "
        "message, so it is not placed. The same words with other symbols or numbers are in 1 more "
        "message."
    )


@pytest.mark.parametrize(
    "texts", [("fetch 2.5 kilos", "fetch 2 now"), ("fetch 2 now", "fetch 2.5 kilos")]
)
def test_each_text_of_a_record_that_writes_two_is_read_for_its_own_numbers(conn, texts) -> None:
    """Found in the text that holds the whole number, never by the one that cuts it."""
    _say(conn, TEXTS_APART.join(texts))
    index = Index.from_db(conn)
    ((start, end),) = find("fetch 2", index).found[0].spans
    body = TEXTS_APART.join(texts)
    assert body[start:].startswith("fetch 2 now") and end - start == len("fetch 2")
    (lk,) = exhibit_lookups(conn, _add(conn, "fetch 2").id, index)
    assert (lk.found, lk.near, lk.loose) == (1, 0, 0)
    _say(conn, TEXTS_APART.join(["fetch 2.5 kilos", "fetch 2,000 now"]))
    index = Index.from_db(conn)
    assert not find("fetch 2", index).found and not find_every("fetch 2", index).found


@pytest.mark.parametrize("texts", [("ok", "-5 to the lot"), ("5", "2.5 it is")])
def test_a_number_is_read_the_same_when_a_match_is_checked_again(conn, texts) -> None:
    """The second text's own first line: the first text's end is no list above it."""
    _say(conn, TEXTS_APART.join(texts))
    words, body = texts[1].lstrip("-").removeprefix("2."), TEXTS_APART.join(texts)
    assert not find(words, Index.from_db(conn)).found
    at = body.rindex(words)
    span, ref = (at, at + len(words)), SourceRef(source_id="s", locator="l")
    m = Found("x", ref, MatchMethod.EXACT, (span,), ((0, len(words)),))
    assert not verify(words, body, m)


def test_words_in_front_that_were_not_compared_are_said_for_another_number_too(conn) -> None:
    _say(conn, "bring €500 to the lot")
    section = exhibit_section(conn, _add(conn, "Tell him this: bring $500 to the lot"))
    assert "are in 1 message. In at least one, " in section
    assert "Tell him this:" in section.split("In at least one, ")[1].split("was not compared")[0]


def test_no_message_text_stays_in_the_number_cache_once_a_case_is_locked() -> None:
    cuts_short("bring 1 500 to the lot", 0, 7)
    assert whole_numbers.cache_info().currsize and spaced_thousands.cache_info().currsize
    encryption.forget_all()
    assert not whole_numbers.cache_info().currsize
    assert not spaced_thousands.cache_info().currsize
    assert not match._folded_once.cache_info().currsize


@pytest.mark.parametrize(
    ("quoted", "held"),
    [
        ("3) 1,500 call 900 ok \u2013 no... no", "500 call 3 ok no no"),  # a word said twice
        ("3) me... 8:30 no... no \u2013 900 now", "me 8:30 no no 3 now"),
        ("8:30... 8:30 \u2013 no no ok now 900 \u2013", "8:30 8:30 no no ok now 1,500"),
    ],
)
def test_a_word_or_number_said_twice_with_another_number_is_not_found(quoted, held) -> None:
    index = Index([Body("m0", "p", "0", held)])
    assert not find(quoted, index).found
    out = find_every(quoted, index)
    assert (out.found, set(out.cut)) == ([], {"m0"})


@pytest.mark.parametrize(
    ("line", "held", "beside"),
    [
        ("612 345 678 | call me now", "call me now", "3 - call me now"),
        ("Petrov: 0 800 123 456 | call me now", "call me now", "after 3 | call me now"),
        ("(919) 555-0142 | bring it", "bring it", "2) bring it"),
    ],
)
def test_a_senders_number_before_a_bar_is_not_compared(line, held, beside) -> None:
    index = Index([Body("0", "s", "0", held), Body("1", "s", "1", beside)])
    assert "0" in [f.record_id for f in find(line, index).found]
    assert "0" in [f.record_id for f in find_every(line, index).found]


@pytest.mark.parametrize(
    ("line", "held"),
    [
        ("3... no me \u2013 ok 8:30 now ok", "900 no me ok 900 now ok"),
        ("Petrov: 3... bring it: call me now", "500 bring it call me now"),
    ],
)
def test_a_number_before_three_dots_is_no_list_number(line, held) -> None:
    index = Index([Body("0", "s", "0", held)])
    assert not find(line, index).found and not find_every(line, index).found
    assert set(find_every(line, index).cut) == {"0"}


@pytest.mark.parametrize(
    ("line", "held", "found"),
    [
        ("500 - call me now", ["he owes 500.50: call me now"], []),
        ("1. need 2: call me now", ["need 2.5: call me now"], []),
        ("2) call me back", ["call me back", "at 7, call me back"], ["0"]),
        (
            "2) call me back",
            ["at 7, call me back, ok call me back"],
            ["0"],
        ),  # it stands there once without
        ("2) call me back", ["call mom at 7\ncall me back"], ["0"]),  # on a line of its own
        ("2) kids are asleep", ["3 kids are asleep", "ok\nkids are asleep"], ["1"]),
        ("нужно 2: call me now", ["he owes 2.5: call me now"], []),
        # a label's own time, date or phone number is not the message's
        ("8:14: call me now", ["at 9 call me now"], ["0"]),
        ("3/14/2026 8:14 PM - call me now", ["at 9 call me now"], ["0"]),
        ("2026-03-14 20:14:05 +0000: call me now", ["at 9 call me now"], ["0"]),
        ("+1 555 010 2233: call me now", ["at 9 call me now"], ["0"]),
        # nor are the first digits of a long number that the line has without them
        ("1) 612 345 678 is mine", ["+34 612 345 678 is mine"], ["0"]),
    ],
)
def test_a_message_with_another_number_right_in_front_is_left_out(conn, line, held, found) -> None:
    index = Index([Body(str(i), "s", str(i), text) for i, text in enumerate(held)])
    out = find_every(line, index)
    others = {str(i) for i in range(len(held))} - set(found)
    assert ([f.record_id for f in out.found], set(out.cut)) == (found, others)
    assert [f.record_id for f in find(line, index).found] == found
    _say(conn, *held)
    lk = look_up(conn, line, 1, Index.from_db(conn))
    assert (lk.found, lk.loose, lk.near) == (len(found), 0, len(others))
    if not found:  # the numbers were compared, so no page says that they were not
        assert "not compared" not in other_symbols_text(conn, lk)


def test_a_record_of_two_texts_is_near_whichever_has_the_other_number(conn) -> None:
    for held in (["at 7, need 2", "need 2.5"], ["need 2.5", "at 7, need 2"]):
        index = Index([Body("0", "s", "0", TEXTS_APART.join(held))])
        assert set(find_every("3) need 2", index).behind) == {"0"}


def test_a_message_left_out_beside_one_that_holds_more_of_the_line(conn) -> None:
    held = ["at 7 - call me back", "Petrov: 500 - call me back"]
    index = Index([Body(str(i), "s", str(i), text) for i, text in enumerate(held)])
    assert set(find_every("Petrov: 2 - call me back", index).cut) == {"1"}
    _say(conn, *held)
    lk = look_up(conn, "Petrov: 2 - call me back", 1, Index.from_db(conn))
    assert (lk.found, lk.loose, lk.near) == (0, 0, 1)


def test_a_long_run_of_codes_is_looked_up_in_time(monkeypatch) -> None:
    monkeypatch.setattr("core.selection.picks.place", lambda conn, found: ())
    for group in ("123", "000"):
        message = "codes " + "-".join([group] * 1500)
        index = Index([Body("0", "s", "0", message)])
        began = time.perf_counter()
        for line in ("codes, " + "-".join([group] * 4), f"2) {group}-{group}-{group}", message):
            look_up(None, line, 1, index)
        assert time.perf_counter() - began < 6


def test_every_front_and_mark_with_another_number_in_front_of_the_same_words() -> None:
    """No line is found behind another number, whatever marks stand behind the two and whatever
    stands in front of them; and the words alone, in a third message, are still found."""
    marks = (": ", ") ", "] ", "> ", "| ", " - ", " \u2013 ", " \u2014 ")
    numbers = ("500", "500.50", "-500", "$500", "2 1/2")
    fronts = ("{}", "1. need {}", "3) owe him {}", "#3 {}", "ok {}", "Petrov: {}")
    for front, ours, theirs in product(fronts, marks, (*marks, ", ", " ")):
        for mine, other in permutations(numbers, 2):
            line = f"{front.format(mine)}{ours}call me now"
            index = Index([Body("0", "s", "0", f"he owes {other}{theirs}call me now")])
            assert not find(line, index).found and not find_every(line, index).found, line
            assert set(find_every(line, index).cut) == {"0"}, line
        plain = Index([*index.bodies, Body("1", "s", "1", "call me now")])
        if theirs in (", ", " "):
            assert [f.record_id for f in find(line, plain).found] == ["1"], line

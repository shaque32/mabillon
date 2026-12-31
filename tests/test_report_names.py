"""The case's ids shown by name on the screen and in the report (core/report/names.py)."""

from __future__ import annotations

import html
import re
import sqlite3

import pytest

from core.audit.invariants import QUOTED_SPAN
from core.report.names import Names
from core.report.why import reason_html


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.executescript(
        "CREATE TABLE persons (id TEXT, name TEXT);"
        "CREATE TABLE devices (id TEXT, label TEXT);"
        "CREATE TABLE accounts (id TEXT, app TEXT, identifier TEXT);"
        "INSERT INTO persons VALUES ('person:dev:item1:owner', 'Daniel Petrov');"
        "INSERT INTO devices VALUES ('dev:item1', 'Apple iPhone 13 (A2482)');"
        "INSERT INTO accounts VALUES ('acct:item1:Telegram:5551234', 'Telegram', '5551234');"
        "INSERT INTO accounts VALUES ('acct:item2:Telegram:5551234', 'Telegram', '5551234');"
    )
    yield c
    c.close()


def test_ids_show_by_name_with_the_id_kept_in_the_title(conn):
    names = Names(conn)
    text = (
        "dev:item1 holds eq 13 messages between person:dev:item1:owner and "
        "acct:item1:Telegram:5551234/acct:item2:Telegram:5551234."
    )
    out = names.html(text)
    plain = re.sub(r"<[^>]+>", "", out)
    assert plain == (
        "Apple iPhone 13 (A2482) holds exactly 13 messages between Daniel Petrov and "
        "Telegram 5551234."  # one account held on two phones is named once
    )
    assert "<span title='person:dev:item1:owner'>" in out
    # each name is the case's text, which the forbidden-word check leaves as written
    assert len(QUOTED_SPAN.findall(out)) == 3


def test_an_id_inside_another_id_stays_whole(conn):
    out = Names(conn).html("per stipulation stip:device_owner:dev:item1")
    assert out == "per stipulation stip:device_owner:dev:item1"


def test_an_id_the_case_does_not_name_stays_as_written(conn):
    assert Names(conn).html("belongs to person:sokolov") == "belongs to person:sokolov"


def test_the_key_lists_each_name_once_whatever_the_ids_case(conn):
    names = Names(conn)
    names.html("acct:item1:Telegram:5551234 and acct:item1:telegram:5551234 and dev:item1")
    key = names.key_table()
    assert key.count("acct:item1:") == 1
    assert '<td class="mono">dev:item1</td>' in key
    assert Names(conn).key_table() == ""


def test_two_people_named_alike_keep_their_ids(conn):
    conn.execute("INSERT INTO persons VALUES ('person:dev:item2:owner', 'Daniel Petrov')")
    out = re.sub(r"<[^>]+>", "", Names(conn).html("person:dev:item1:owner"))
    assert out == "Daniel Petrov (person:dev:item1:owner)"


def test_only_the_fillers_count_wording_becomes_words(conn):
    shown = Names(conn).html("Messages containing 'lt 3 left' verbatim; dev:item1 holds ge 2 calls")
    out = html.unescape(re.sub(r"<[^>]+>", "", shown))
    assert "'lt 3 left'" in out and "holds at least 2 calls" in out


def _quoting(conn):
    conn.executescript(
        "CREATE TABLE claims (id TEXT, text TEXT);"
        "INSERT INTO claims VALUES ('D22', 'On May 2, 2023, SUBJECT-1 wrote on Twitter: "
        "\"Done. It''s been deleted.\"');"
    )
    return Names(conn)


@pytest.mark.parametrize(
    "text",
    [
        # an assumption's text, a rule's reason and a check's search line (lowercased, curly)
        'The message "Done. It\'s been deleted." was sent by person:dev:item1:owner on Twitter',
        "Rule 2: 'The words \"Done. It's been deleted.\" mean what the claim says they mean' is "
        "not covered by a passing check or an accepted supporting item.",
        "Messages containing “done. it’s been deleted.” (verbatim)",
    ],
)
def test_words_quoted_from_a_claim_print_as_cited(conn, text):
    # Validation run 3: a claim quoting "It's been deleted." stopped the whole report, because
    # its words came back inside Mabillon's own sentences unmarked.
    from core.audit.invariants import check_report_text

    out = _quoting(conn).html(text)
    check_report_text(f"<p>{out}</p>")
    assert "Daniel Petrov" in out or "person:" not in text


def test_quoted_words_no_claim_holds_stay_the_tools_own(conn):
    from core.audit.invariants import InvariantViolation, check_report_text

    out = _quoting(conn).html('The phone "was deleted" by person:dev:item1:owner')
    with pytest.raises(InvariantViolation, match="deleted"):
        check_report_text(f"<p>{out}</p>")


def test_quoted_words_are_cited_only_as_whole_words(conn):
    from core.audit.invariants import InvariantViolation, check_report_text

    conn.executescript(
        "CREATE TABLE claims (id TEXT, text TEXT);"
        "INSERT INTO claims VALUES ('C1', 'He wrote \"the file stays undeleted here\".');"
        "INSERT INTO claims VALUES ('C2', 'She wrote one word: \"leader\".');"
    )
    names = Names(conn)
    marked = names.html('The record was marked "deleted".')
    # "deleted" stands only inside "undeleted": the tool's own word, checked
    with pytest.raises(InvariantViolation, match="deleted"):
        check_report_text("<p>" + marked + "</p>")
    # a one-word quote the claim makes is the document's word
    check_report_text("<p>" + names.html('The words "leader" mean what the claim says') + "</p>")


def test_a_claims_own_lines_cite_only_its_own_quotes(conn):
    from core.audit.invariants import InvariantViolation, check_report_text

    own, other = 'He wrote "it was deleted".', 'She wrote "see you at nine".'
    conn.execute("CREATE TABLE claims (id TEXT, text TEXT)")
    conn.executemany("INSERT INTO claims VALUES (?, ?)", [("C1", own), ("C2", other)])
    line = 'The message "it was deleted" was sent by person:dev:item1:owner'
    names = Names(conn)
    check_report_text("<p>" + names.for_claim(own).html(line) + "</p>")
    with pytest.raises(InvariantViolation, match="deleted"):  # another claim's words
        check_report_text("<p>" + names.for_claim(other).html(line) + "</p>")
    # the key of names shown stays shared with the report
    assert "person:dev:item1:owner" in names.used


def test_a_quoted_backslash_is_compared_as_written_first(conn):
    """A template prints the claim's quote raw, so a Windows path's backslash is not an escape
    (Greptile on #235): the words are compared as printed before Python's escapes are read."""
    from core.audit.invariants import check_report_text

    conn.executescript(
        "CREATE TABLE claims (id TEXT, text TEXT);"
        "INSERT INTO claims VALUES ('C1', 'PETROV wrote \"deleted C:\\temp\".');"
    )
    names = Names(conn)
    assert "C:\\temp" in conn.execute("SELECT text FROM claims").fetchone()[0]
    check_report_text(
        "<p>" + names.html('The message "deleted C:\\temp" was sent by PETROV') + "</p>"
    )
    check_report_text(
        "<p>" + names.html("'deleted C:\\\\temp' is not inside quotation marks") + "</p>"
    )


def test_a_quote_of_the_claim_is_printed_without_pythons_escapes(conn):
    """The rules write a part of a claim as Python does, so words with both an apostrophe and a
    quotation mark hold a backslash there. The page shows them as the document does (citation
    checker, 2026-12-31)."""
    claim = "The log shows that the battery was \"76%, so not 'service.'\" PETROV's note agrees."
    conn.execute("CREATE TABLE claims (id TEXT, text TEXT)")
    conn.execute("INSERT INTO claims VALUES ('C1', ?)", (claim,))
    names = Names(conn).for_claim(claim)
    for words in (" that the battery was \"76%, so not 'service.'\"", "PETROV's note", "The log"):
        for line in (
            f"Rule 5c: {words!r}: no expert or counsel has decided it.",
            f"Rule 5c: {words!r} differs from the records it cites (accepted by an expert).",
            f"Rule 5b: {words!r}: rests on msg:p1:1 (accepted by an expert).",
        ):
            for show in (names.html, names.cite, lambda t: reason_html(names.cite, t)):
                text = html.unescape(re.sub(r"<[^>]+>", "", show(line)))
                assert words in text and "\\" not in text
    other = 'the battery isn\'t "fine"'  # words no claim holds stay as they were stored
    assert "\\" in names.html(f"Rule 5c: {other!r} is open.")


def test_a_colon_after_an_id_is_the_sentences_not_the_ids(conn):
    # "placed by acct:...:5551234: every call ..." showed "Telegram 5551234:" as a cited name
    # (fidelity validation 2026-12-15)
    out = Names(conn).html("No such call was placed by acct:item1:Telegram:5551234: every call")
    assert "<span title='acct:item1:Telegram:5551234'>" in out
    assert re.sub(r"<[^>]+>", "", out) == "No such call was placed by Telegram 5551234: every call"


def test_a_handle_joined_to_an_account_by_a_slash_is_not_part_of_its_name(conn):
    # the filler writes "acct:.../This Is DFIRTwo"; the screen cited "Instagram 49849116416/This"
    # as the account's name (fidelity validation 2026-12-15)
    out = Names(conn).html("a call with acct:item1:Telegram:5551234/Petrov Two on Telegram")
    assert "<span title='acct:item1:Telegram:5551234'>" in out
    assert re.sub(r"<[^>]+>", "", out) == "a call with Telegram 5551234/Petrov Two on Telegram"
    # two accounts joined by a slash stay one name
    out = Names(conn).html("acct:item1:Telegram:5551234/acct:item2:Telegram:5551234 called")
    assert re.sub(r"<[^>]+>", "", out) == "Telegram 5551234 called"


def test_an_account_id_with_a_space_is_named_whole(conn):
    # "acct:item1:Native Messages:+15551234567" stopped at the space; a GroupMe id holding
    # "DFIR Two" was cited as "GroupMe name:participants:name:DFIR" (fidelity validation 2026-12-15)
    conn.execute(
        "INSERT INTO accounts VALUES ('acct:item1:Native Messages:+15551234567', "
        "'Native Messages', '+15551234567')"
    )
    conn.execute(
        "INSERT INTO accounts VALUES ('acct:item1:GroupMe:name:Ann Lee|name:Bo', 'GroupMe', "
        "'name:Ann Lee|name:Bo')"
    )
    names = Names(conn)
    out = names.html(
        "sent by acct:item1:Native Messages:+15551234567 to "
        "acct:item1:GroupMe:name:Ann Lee|name:Bo."
    )
    assert re.sub(r"<[^>]+>", "", out) == (
        "sent by Native Messages +15551234567 to GroupMe name:Ann Lee|name:Bo."
    )
    assert "<span title='acct:item1:Native Messages:+15551234567'>" in out
    # an id the case does not hold still stops at the space
    assert Names(conn).html("by acct:item1:Signal Two:5") == "by acct:item1:Signal Two:5"
    # a longer id written here never shows under a shorter held id's name (review of #299)
    out = Names(conn).html("by acct:item1:Native Messages:+155512345678 then")
    assert "acct:item1:Native Messages:+15551234567'" not in out
    # ids joined by "/" or "|" are each named whole (independent re-run of the tracer)
    out = Names(conn).html(
        "by acct:item1:Native Messages:+15551234567/acct:item1:GroupMe:name:Ann Lee|name:Bo"
    )
    assert re.sub(r"<[^>]+>", "", out) == (
        "by Native Messages +15551234567/GroupMe name:Ann Lee|name:Bo"
    )
    # an id cut at a bracket, not a space, is named whole too (review of #299, round 2)
    conn.execute(
        "INSERT INTO accounts VALUES ('acct:item1:WhatsApp:(919)888-7386', 'WhatsApp', "
        "'(919)888-7386')"
    )
    out = Names(conn).html("from acct:item1:WhatsApp:(919)888-7386, twice")
    assert re.sub(r"<[^>]+>", "", out) == "from WhatsApp (919)888-7386, twice"
    out = Names(conn).html("by acct:item1:Native Messages:+15551234567/ Signal")
    assert re.sub(r"<[^>]+>", "", out) == "by Native Messages +15551234567/ Signal"

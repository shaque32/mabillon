"""A name one account shows, which the contact list also saves with another number.

`resolve_handle` reads a saved contact only when its number is written with "+". A contact list
saves most numbers another way ("(919) 555-0103"), and an address or an app's id too, so a check
read one account of the name and passed over the records on the other: two messages that day were
"at most two", and the claim came out Supported, with two more from the saved number the same day.
(Neighbour of bug hunt find I37.)

A check now stays open where the records on such an account would change its outcome, and keeps
its outcome where they would not. Every name, number and message is invented."""

import html
import itertools
import json
import re
import sqlite3
from datetime import datetime as D

import pytest

from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import TemplateAssumptionBuilder
from core.audit.checks import _common, run_checks
from core.audit.invariants import check_report_text
from core.audit.rules import decide_verdict
from core.contracts import CheckOutcome, Claim, ClaimStatus, ClaimType, Verdict
from core.db import apply_schema, connect
from core.pipeline import load_stipulations
from core.report.record_names import Labels, RecordNames
from tests.checks.helpers import check, someone_elses, text, window
from tests.fake_model import FakeModel
from tests.test_assumption_filler import DRAFT

PASS, FAIL, OPEN = CheckOutcome.PASS, CheckOutcome.FAIL, CheckOutcome.INCONCLUSIVE
DANA, NAME = "person:dana", "Alex Sokolov"
OWN, OWN_WA, SHOWN, SAVED = "a:own", "a:own-wa", "a:shown", "a:saved"
CONTACT = "contact:p1:7"
DAY = window(D(2026, 3, 20), D(2026, 3, 21), "On March 20, 2026")
# how a contact list may write +1 919 555 0103, but for the "+" form the checks read already
WRITTEN = ["9195550103", "(919) 555-0103", "919-555-0103", "19195550103", "1 (919) 555-0103"]
# names tools give the app of a phone's own messages and calls
OWN_APPS = ["SMS", "Native Messages", "Android Messages", "Phone", "unknown", "Call Log"]


def case(
    saved: str | None = "(919) 555-0103",
    *,
    app: str = "SMS",
    ident: str = "+19195550103",
    that_day: tuple[str, ...] = ("meet at the dock",),
    name: str = NAME,
) -> sqlite3.Connection:
    """One phone, a full extraction in New York time, whose user Dana is tied to her accounts by
    confirmed links. A WhatsApp account shows the name: one message each way on March 20. Another
    account (`ident` on `app`) wrote `that_day` on March 20, and the contact list saves `name`
    with `saved`."""
    conn = connect(":memory:")
    apply_schema(conn)
    conn.execute(
        "INSERT INTO sources VALUES ('p1', 'synthetic', 'full_extraction', 'file_system', 'f',"
        " '0', NULL, NULL, NULL, '2026-05-01T00:00:00Z')"
    )
    conn.execute(
        "INSERT INTO devices VALUES ('dev:p1', 'p1', 'x', 'phone', NULL, NULL, 'America/New_York')"
    )
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', ?, ?, ?, ?)",
        [
            (OWN, "dev:p1", app, "+12125550100", None),
            (OWN_WA, "dev:p1", "WhatsApp", "12125550100@s.whatsapp.net", None),
            (SHOWN, None, "WhatsApp", "19195550102@s.whatsapp.net", NAME),
            (SAVED, None, app, ident, None),
        ],
    )
    for t, a in (("t1", "WhatsApp"), ("t2", app)):
        conn.execute("INSERT INTO threads VALUES (?, 'p1', 'x', NULL, ?, NULL)", (t, a))
    said = [
        ("m:first", "t1", SHOWN, "2026-03-01T12:00:00Z", "start", OWN_WA),
        ("m:early", "t1", SHOWN, "2026-03-10T16:00:00Z", "see you", OWN_WA),
        ("m:in", "t1", SHOWN, "2026-03-20T16:00:00Z", "are you there", OWN_WA),
        ("m:out", "t1", OWN_WA, "2026-03-20T17:00:00Z", "yes", SHOWN),
        ("m:last", "t1", OWN_WA, "2026-03-31T12:00:00Z", "end", SHOWN),
        ("m:s0", "t2", SAVED, "2026-03-02T12:00:00Z", "hello", OWN),
        *(
            (f"m:s{i}", "t2", SAVED, f"2026-03-20T19:0{i}:00Z", body, OWN)
            for i, body in enumerate(that_day, 1)
        ),
    ]
    for mid, thread, sender, ts, body, to in said:
        conn.execute(
            "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
            " ts_utc, body) VALUES (?, 'p1', 'x', ?, ?, ?, ?, ?)",
            (mid, thread, sender, "outgoing" if "own" in sender else "incoming", ts, body),
        )
        conn.execute(
            "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)", (mid, to)
        )
    if saved is not None:
        conn.execute(
            "INSERT INTO contacts (id, source_id, locator, name, identifier) VALUES"
            " (?, 'p1', 'x', ?, ?)",
            (CONTACT, name, saved),
        )
    conn.execute("INSERT INTO persons VALUES (?, 'DANA KOWALSKI', 'expert:test')", (DANA,))
    for own in (OWN, OWN_WA):
        conn.execute(
            "INSERT INTO identity_links VALUES (?, ?, ?, 'confirmed', 'confirmed', 'test',"
            " 'expert:test', '2026-10-07T00:00:00Z')",
            (f"link:{own}", own, DANA),
        )
    return conn


def count(conn: sqlite3.Connection, n: int = 2, op: str = "le", **kw):
    kw = {"person_ids": [DANA], "handles": [NAME], "window": DAY, **kw}
    return check(conn, "message_count", device_ids=["dev:p1"], expected_count=n, count_op=op, **kw)


def absence(conn: sqlite3.Connection, day: int = 21, **kw):
    w = window(D(2026, 3, day), D(2026, 3, day + 1), f"On March {day}, 2026")
    return check(conn, "no_contact", person_ids=[DANA], handles=[NAME], window=w, **kw)


# ---------------------------------------------------------------- the claim as a user meets it


def filled(conn: sqlite3.Connection, words: str, kind: ClaimType, *rows: dict):
    """The claim, the parts the filler makes of a canned answer (no model), and why it left some
    out."""
    conn.execute(
        "INSERT INTO sources (id, kind, fidelity, extraction_type, file_name, sha256,"
        " imported_at_utc) VALUES ('doc', 'govdoc', 'unknown', 'not_applicable', 'a.pdf', ?,"
        " '2026-12-30T00:00:00Z')",
        ("0" * 64,),
    )
    conn.execute("INSERT INTO govdocs (id, source_id, title, doc_kind)"
                 " VALUES ('gd', 'doc', 'Affidavit', 'affidavit')")  # fmt: skip
    conn.execute("INSERT INTO govdoc_paragraphs (id, govdoc_id, page, para_no, label, text,"
                 " char_start, char_end) VALUES ('para:1', 'gd', 1, 1, '1', ?, 0, ?)",
                 (words, len(words)))  # fmt: skip
    blank = dict(people=[], accounts=[], handles=[], phones=[], channels=[], quoted_text="",
                 count=None, duration=None, window=None)  # fmt: skip
    answer = json.dumps({"assumptions": [blank | r for r in rows]})
    c = Claim(id="X1", paragraph_id="para:1", text=words, claim_type=kind,
              status=ClaimStatus.ACCEPTED)  # fmt: skip
    filler = LocalAssumptionFiller(FakeModel(answer), conn, template=DRAFT)
    made = TemplateAssumptionBuilder(filler).build(c)
    return c, made, " ".join(d.reason for d in filler.drops)


def verdict(conn: sqlite3.Connection, words: str, kind: ClaimType, *rows: dict):
    """The claim through the filler, the checks and the rules: its verdict, and each check."""
    c, made, why = filled(conn, words, kind, *rows)
    assert made, why
    results = [r for a in made for r in run_checks(a, conn)]
    return decide_verdict(c, made, [], results, load_stipulations(conn), "run:1"), results


AT_MOST = (
    "On March 20, 2026, on dev:p1, DANA KOWALSKI and Alex Sokolov exchanged at most two messages."
)
AT_MOST_ROW = {
    "template_id": "message_count",
    "people": ["DANA KOWALSKI"],
    "handles": [NAME],
    "phones": ["dev:p1"],
    "count": {"value": 2},
    "window": {
        "as_written": "On March 20, 2026",
        "start": "2026-03-20T00:00",
        "end": "2026-03-21T00:00",
        "zone": "phone",
    },
}


@pytest.mark.parametrize("saved", WRITTEN)
def test_messages_from_the_saved_number_keep_at_most_two_from_being_supported(saved: str) -> None:
    v, (r,) = verdict(case(saved), AT_MOST, ClaimType.COUNT, AT_MOST_ROW)
    assert r.outcome is OPEN, text(r)
    assert v.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize(
    "conn",
    [
        someone_elses(case(None), SAVED),  # the contact list does not save the name
        case(that_day=()),  # the saved number wrote on another day only
        someone_elses(case("(919) 555-0199"), SAVED),  # no record is on the saved number
        someone_elses(case(name="Alex S"), SAVED),  # the number is saved under another name
    ],
    ids=["not saved", "silent that day", "no such account", "another name"],
)
def test_at_most_two_is_supported_where_the_saved_number_changes_nothing(conn) -> None:
    v, (r,) = verdict(conn, AT_MOST, ClaimType.COUNT, AT_MOST_ROW)
    assert r.outcome is PASS, text(r)
    assert v.verdict is Verdict.SUPPORTED


def test_the_day_of_a_quote_is_not_contradicted_where_the_saved_number_wrote_it() -> None:
    words = 'On March 20, 2026, Alex Sokolov wrote "see you".'
    quote = {"handles": [NAME], "quoted_text": "see you"}
    rows = (
        {"template_id": "sender", **quote},
        {"template_id": "record_time", **quote, "window": AT_MOST_ROW["window"]},
    )
    v, results = verdict(case(that_day=("see you",)), words, ClaimType.COMMUNICATION, *rows)
    assert [r.outcome for r in results] == [OPEN, OPEN], [text(r) for r in results]
    assert v.verdict is Verdict.UNPROVEN
    # nobody wrote it that day: the one account of the name wrote it on March 10
    v, results = verdict(case(), words, ClaimType.COMMUNICATION, *rows)
    assert v.verdict is Verdict.CONTRADICTED, [text(r) for r in results]


# ---------------------------------------------------------------- what the check says


def test_the_line_names_the_contact_and_the_records_that_change_the_count() -> None:
    r = count(case(that_day=("one", "two")))
    assert r.outcome is OPEN
    assert "Counted 2; the claim says at most 2" in r.detail
    assert (
        f'"{NAME}" -> also tel +19195550103 (saved contact {CONTACT}). 2 messages are with tel '
        "+19195550103. No confirmed link says who used that account, so they may be between the "
        "two: m:s1, m:s2. To settle this, an expert says under People and accounts whose it is. "
    ) in r.detail
    assert {"m:in", "m:out", "m:s1", "m:s2"} <= set(r.record_ids)


@pytest.mark.parametrize(
    ("name", "saved", "app", "ident", "says"),
    [
        ("Leader", "(919) 555-0103", "SMS", "+19195550103", "-> also tel +19195550103"),
        ("Deleted Account", "(919) 555-0103", "SMS", "+19195550103", "-> also tel +1919"),
        # a label for the address, of the kind the page's own rules give it
        (NAME, "leader@example.com", "iMessage", "leader@example.com", "-> also tel ["),
        (NAME, "leader@example.com", "SMS", "+19195550103", None),
    ],
)
def test_a_word_mabillon_never_prints_stays_the_records(name, saved, app, ident, says) -> None:
    """A page refuses such a word in a sentence of its own, whoever is called by it."""
    conn = case(saved, app=app, ident=ident, name=name)
    filled(conn, f"DANA KOWALSKI and {name} spoke.", ClaimType.COMMUNICATION)  # the claim says it
    conn.execute(
        "UPDATE accounts SET display_name = ? WHERE id = ?", (name if says else None, SHOWN)
    )
    r = count(conn, handles=[name])
    assert r.outcome is OPEN
    page, _names = Labels(RecordNames(conn)).write(f"<p>{html.escape(r.detail)}</p>")
    check_report_text(page)
    said = says or f"Only the contact list has it: {CONTACT} ([contact number 1])"
    assert said in html.unescape(re.sub(r"<[^>]*>", "", page)), page


# ---------------------------------------------------------------- the other checks


@pytest.mark.parametrize("saved", WRITTEN)
def test_no_contact_does_not_pass_over_the_saved_number(saved: str) -> None:
    assert absence(case(saved)).outcome is PASS  # neither wrote on March 21
    conn = case(saved)
    conn.execute("UPDATE messages SET ts_utc = '2026-03-21T15:00:00Z' WHERE id = 'm:s1'")
    r = absence(conn)
    assert r.outcome is OPEN and "m:s1" in r.record_ids, text(r)


@pytest.mark.parametrize(
    ("n", "op", "outcome"),
    [
        (2, "eq", OPEN),  # two with the account that shows the name, three with both
        (2, "le", OPEN),
        (3, "le", PASS),
        (2, "ge", PASS),
        (1, "le", OPEN),  # the saved number alone wrote one, and the claim may mean it
        (1, "eq", OPEN),
        (0, "le", FAIL),  # each of them wrote
    ],
)
def test_a_count_stays_open_only_where_the_saved_number_changes_it(n, op, outcome) -> None:
    r = count(case(), n, op)
    assert r.outcome is outcome, text(r)


def test_a_claim_the_saved_number_alone_would_fit_is_not_contradicted() -> None:
    """The claim may mean whom the contact list saves by the name, not whom the app shows so."""
    r = count(case(), 1, "eq")
    assert "Counted 2; the claim says exactly 1" in r.detail
    assert r.detail.endswith(
        f'"{NAME}" -> also tel +19195550103 (saved contact {CONTACT}). The claim may mean that '
        "account alone, whose records do not contradict it, so it stays open: m:s1."
    ), r.detail
    # no message at all with the saved number that day
    r = absence(case(that_day=()), day=20)
    assert r.outcome is OPEN, text(r)
    assert r.detail.endswith("whose records do not contradict it, so it stays open."), r.detail
    # both wrote, and the contact list saves nobody by the name
    for conn in (case(), case(None)):
        r = absence(conn, day=20)
        assert r.outcome is FAIL and "stays open" not in r.detail, text(r)


def test_the_partys_own_number_on_another_app_is_not_somebody_else() -> None:
    """The contact's number is the one the name's own account is on, so a claim that means its
    text messages means that account too: too many there are too many."""
    conn = case("(919) 555-0102", ident="+19195550102", that_day=())
    r = count(conn, 1, "eq")
    assert r.outcome is FAIL, text(r)
    assert absence(conn, day=20).outcome is FAIL
    conn = case("(919) 555-0102", ident="+19195550102")  # and one text message that day
    assert count(conn, 1, "eq").outcome is FAIL
    assert count(conn, 2, "eq").outcome is OPEN  # two on WhatsApp, three with the text message


@pytest.mark.parametrize(
    ("shown", "saved", "app", "ident"),
    [
        ("447700900102", "07700 900102", "Native Messages", "07700900102"),
        ("447700900102", "07700 900102", "SMS", "07700900102"),
        ("4915112340002", "0151/12340002", "Native Messages", "015112340002"),
        ("33612340002", "06 12 34 00 02", "Native Messages", "0612340002"),
        ("5215512340002", "55 1234 0002", "Native Messages", "5512340002"),
        ("79161230002", "8 916 123-00-02", "Native Messages", "89161230002"),
        ("553112340002", "(31) 91234-0002", "SMS", "+5531912340002"),
        ("19195550102", "555-0102", "Native Messages", "5550102"),
        ("19195550102", "555-0102", "Native Messages", "+19195550102"),
        ("19195550102", "(919) 555-0102", "SMS", "Alex Sokolov <+19195550102>"),
        ("19195550102", "(919) 555-0102", "SMS", "n19195550102"),
    ],
)
def test_nor_is_it_in_another_spelling(shown: str, saved: str, app: str, ident: str) -> None:
    """The name's own WhatsApp account and the phone's texts with the same number, as dialled at
    home or with no area code: two that day are not "exactly one", whichever the claim means."""
    conn = case(saved, app=app, ident=ident, that_day=())
    conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?",
                 (f"{shown}@s.whatsapp.net", SHOWN))  # fmt: skip
    r = count(conn, 1, "eq")
    assert r.outcome is FAIL, text(r)
    assert absence(conn, day=20).outcome is FAIL
    # and one text message that day: three with it
    conn.execute("UPDATE messages SET ts_utc = '2026-03-20T19:00:00Z' WHERE id = 'm:s0'")
    assert count(conn, 1, "eq").outcome is FAIL
    assert count(conn, 2, "eq").outcome is OPEN


def _with_a_third(conn: sqlite3.Connection, ident: str, app: str = "SMS") -> None:
    """One more account, which wrote one message on March 20."""
    conn.execute("INSERT INTO accounts VALUES ('a:third', 'p1', 'x', NULL, ?, ?, NULL)",
                 (app, ident))  # fmt: skip
    conn.execute(
        "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id, direction,"
        " ts_utc, body) VALUES ('m:t1', 'p1', 'x', 't2', 'a:third', 'incoming',"
        " '2026-03-20T20:00:00Z', 'three')"
    )
    conn.execute("INSERT INTO message_recipients VALUES ('m:t1', ?, NULL)", (OWN,))


def test_each_number_the_name_is_saved_with_may_be_the_one_the_claim_means() -> None:
    conn = case(that_day=("one", "two"))  # +1 919 555 0103 wrote two that day
    _with_a_third(conn, "+19195550177")
    assert count(conn, 1, "eq").outcome is FAIL
    conn.execute(
        "INSERT INTO contacts (id, source_id, locator, name, identifier) VALUES"
        " ('contact:p1:8', 'p1', 'x', ?, '919-555-0177')",
        (NAME,),
    )
    r = count(conn, 1, "eq")
    assert r.outcome is OPEN, text(r)
    assert r.detail.endswith(
        "The claim may mean one of those accounts alone, whose records do not contradict it, so "
        "it stays open: m:t1."
    ), r.detail


def test_two_accounts_on_the_saved_number_are_read_together() -> None:
    conn = case(that_day=("one",))
    _with_a_third(conn, "19195550103@s.whatsapp.net", "WhatsApp")
    r = count(conn, 1, "eq")  # one text message and one on WhatsApp: two with that number
    assert r.outcome is FAIL, text(r)


def test_so_are_two_that_only_may_be_on_one_number() -> None:
    conn = case("07700 900123", app="Native Messages", ident="07700900123", that_day=("one",))
    _with_a_third(conn, "447700900123@s.whatsapp.net", "WhatsApp")
    assert count(conn, 1, "eq").outcome is FAIL  # one text message and one on WhatsApp
    # a number with no area code may be either of two, so it is read by itself as well
    conn = case("(212) 555-0103", ident="+12125550103", that_day=("one", "two"))
    _with_a_third(conn, "+19195550103")
    conn.execute("INSERT INTO accounts VALUES ('a:local', 'p1', 'x', NULL, 'SMS', '5550103', NULL)")
    conn.execute("UPDATE messages SET sender_account_id = 'a:local' WHERE id = 'm:s2'")
    conn.executemany(
        "INSERT INTO contacts (id, source_id, locator, name, identifier)"
        " VALUES (?, 'p1', 'x', ?, ?)",
        [("contact:p1:8", NAME, "(919) 555-0103"), ("contact:p1:9", NAME, "555-0103")],
    )
    r = count(conn, 1, "eq")
    assert r.outcome is OPEN and "m:s2" in r.record_ids, text(r)


def with_accounts(
    saved: tuple[str, ...], *others: tuple[str, str, int], shown: str = "19195550102"
) -> sqlite3.Connection:
    """The contact list saves the name with each number of `saved`. Each of `others` is an account
    (its app and identifier) that wrote so many messages on March 20, where the WhatsApp account
    that shows the name (`shown`) had two."""
    conn = case(None, ident="+13035559999", that_day=())
    conn.execute("UPDATE accounts SET identifier = ? WHERE id = ?",
                 (f"{shown}@s.whatsapp.net", SHOWN))  # fmt: skip
    conn.executemany(
        "INSERT INTO contacts (id, source_id, locator, name, identifier)"
        " VALUES (?, 'p1', 'x', ?, ?)",
        [(f"contact:p1:{i}", NAME, number) for i, number in enumerate(saved, 1)],
    )
    for i, (app, ident, n) in enumerate(others):
        conn.execute("INSERT INTO accounts VALUES (?, 'p1', 'x', NULL, ?, ?, NULL)",
                     (f"a:x{i}", app, ident))  # fmt: skip
        conn.execute("INSERT INTO threads VALUES (?, 'p1', 'x', NULL, ?, NULL)", (f"tx{i}", app))
        for j in range(n + 1):  # and one on another day
            ts = f"2026-03-20T19:{i}{j}:00Z" if j else "2026-03-02T12:00:00Z"
            conn.execute(
                "INSERT INTO messages (id, source_id, locator, thread_id, sender_account_id,"
                " direction, ts_utc, body) VALUES (?, 'p1', 'x', ?, ?, 'incoming', ?, ?)",
                (f"m:x{i}{j}", f"tx{i}", f"a:x{i}", ts, f"words {i} {j}"),
            )
            conn.execute(
                "INSERT INTO message_recipients (message_id, account_id) VALUES (?, ?)",
                (f"m:x{i}{j}", OWN),
            )
    return conn


@pytest.mark.parametrize("last", [False, True], ids=["first", "last"])
@pytest.mark.parametrize(
    ("shown", "saved", "silent", "one"),
    [
        # the number saved for the name ends as the party's own does, and is another
        ("442075550103", "(212) 555-0103", None, ["+12125550103"]),
        ("447700900123", "07800 900123", None, ["+447800900123"]),
        ("12125550111", "020 7555 0111", None, ["+442075550111"]),
        # with no area code it may be either of two, each with one message that day
        ("19195550102", "555-0103", "5550103", ["+17045550103", "+19195550103"]),
        ("19195550102", "555-0103", "+442075550103", ["+17045550103", "+19195550103"]),
        # one of them as it is dialled at home
        ("19195550102", "555-0103", None, ["+12125550103", "020 7555 0103"]),
        # both of one country, whose numbers are of two lengths
        ("19195550102", "234-0002", None, ["+4930912340002", "+493012340002"]),
        ("19195550102", "234-0002", None, ["+553192340002", "+55312340002"]),
        ("19195550102", "5550103", None, ["+4315550103", "+436815550103"]),
    ],
)
def test_two_numbers_that_end_alike_are_not_counted_together(shown, saved, silent, one, last):
    """ "Exactly one message" fits one of the numbers alone, in whichever order they are read."""
    others = [("SMS", ident, 1) for ident in one]
    if silent:
        others.append(("Zangi" if last else "Native Messages", silent, 0))
    r = count(with_accounts((saved,), *others, shown=shown), 1, "eq")
    assert r.outcome is OPEN, text(r)


def test_the_other_name_of_a_party_is_always_read() -> None:
    """The claim writes two names of one party. One, "Lex", is on one account, three messages that
    day; the other is on an account with two, and saved with a number with one."""
    conn = with_accounts(("(919) 555-0103",), ("SMS", "+19195550103", 1), ("Telegram", "@lex", 3))
    conn.execute("UPDATE accounts SET display_name = 'Lex' WHERE id = 'a:x1'")
    names = {"handles": [NAME, "Lex"]}
    assert "Counted 5; the claim says exactly 2" in count(conn, 2, "eq", **names).detail
    assert count(conn, 2, "eq", **names).outcome is FAIL  # no account of the first leaves two
    assert count(conn, 3, "eq", **names).outcome is FAIL
    r = count(conn, 4, "eq", **names)  # Lex's three and one with the saved number
    assert r.outcome is OPEN, text(r)
    assert "m:x01" in r.record_ids and "The claim may mean that account alone" in r.detail


def test_who_wrote_a_quote_stands() -> None:
    r = check(case(), "sender", handles=[NAME], quoted_text="are you there")
    assert r.outcome is PASS, text(r)
    assert "contact list" not in r.detail


def test_a_quote_dated_right_stands() -> None:
    w = window(D(2026, 3, 10), D(2026, 3, 11), "On March 10, 2026")
    conn = case(that_day=("see you",))
    r = check(conn, "record_time", handles=[NAME], quoted_text="see you", window=w)
    assert r.outcome is PASS, text(r)


# ---------------------------------------------------------------- which accounts a contact gives


@pytest.mark.parametrize(
    ("saved", "app", "ident"),
    [
        ("alex@example.com", "iMessage", "alex@example.com"),
        ("Alex@Example.com", "iMessage", "alex@example.com"),
        ("19195550103@s.whatsapp.net", "WhatsApp", "19195550103@s.whatsapp.net"),
        ("(919) 555-0103", "WhatsApp", "19195550103@s.whatsapp.net"),
        ("(919) 555-0103", "Native Messages", "+19195550103"),
        ("9195550103", "Native Messages", "(919) 555-0103"),
        ("+44 7700 900103", "Native Messages", "+447700900103"),
    ],
)
def test_any_account_the_contact_gives_is_read(saved: str, app: str, ident: str) -> None:
    r = count(case(saved, app=app, ident=ident))
    assert r.outcome is OPEN, text(r)


# a number as the contact list saves it, and an account that may be on it
MAY_BE = [
    # bare digits, under the names tools give a phone's own messages and calls
    *(("(919) 555-0103", app, "9195550103") for app in OWN_APPS),
    ("9195550103", "Native Messages", "19195550103"),
    # as it is dialled at home: Britain, Russia, Mexico, Australia, France, Italy
    ("07700 900123", "SMS", "+447700900123"),
    ("0044 7700 900123", "SMS", "+447700900123"),
    ("07700 900123", "WhatsApp", "447700900123@s.whatsapp.net"),
    ("8 916 123-00-02", "SMS", "+79161230002"),
    ("55 1234 0002", "SMS", "+525512340002"),
    ("0412 340 002", "SMS", "+61412340002"),
    ("06 12 34 00 02", "Native Messages", "+33612340002"),
    ("333 123 0002", "SMS", "+393331230002"),
    # one of the two has no area code, or more after it
    ("555-0103", "SMS", "+19195550103"),
    ("(919) 555-0103", "SMS", "555-0103"),
    ("(919) 555-0103 x12", "SMS", "+19195550103"),
    ("442075550103@s.whatsapp.net", "Phone", "+44 20 7555 0103 123"),
    ("19195550103@s.whatsapp.net", "SMS", "+1 555-0103"),
    ("447700900123@s.whatsapp.net", "SMS", "+07700 900123"),
    # both have more after it
    ("919-555-0103 (24h)", "WhatsApp", "19195550103:12@s.whatsapp.net"),
    ("(919) 555 (cell) 0103", "Phone", "9195550103,,12"),
    # digits alone on a chat app may be a number there too
    ("(919) 555-0103", "Signal", "19195550103"),
    # with a slash, or a dash that is no hyphen: Germany, Britain, Nigeria, France
    ("0151/12340002", "SMS", "+4915112340002"),
    ("0151\u201112340002", "WhatsApp", "4915112340002@s.whatsapp.net"),
    ("07700\u2013900123", "SMS", "+447700900123"),
    ("0803/1230002", "SMS", "+2348031230002"),
    ("06/12/34/00/02", "SMS", "+33612340002"),
    ("(919) 555-0103", "Native Messages", "919/555-0103"),
    # a local number of six digits
    ("900123", "SMS", "+447700900123"),
    ("2nd 900123", "SMS", "+447700900123"),
    ("030 123456", "SMS", "+4930123456"),
    # more in front of it, or after it
    ("Mob 07700 900123", "SMS", "+447700900123"),
    ("Tel.0151/12340002", "SMS", "+4915112340002"),
    ("Mobile: 9195550103", "SMS", "+19195550103"),
    ("*67 919 555 0103", "SMS", "+19195550103"),
    ("0xx11 91234-0002", "SMS", "+5511912340002"),
    ("919-555-0103,,4#", "SMS", "+19195550103"),
    ("sip:+19195550103@example.com", "SMS", "+19195550103"),
    # two numbers in one field, with something between them or nothing
    ("919-555-0103 / 919-555-0177", "SMS", "+19195550103"),
    ("9195550177 or 9195550103", "SMS", "+19195550103"),
    ("91955501779195550103", "SMS", "+19195550103"),
    ("555-2103 919", "SMS", "+19195552103"),
    ("18005551212p1234p9195550103", "SMS", "+19195550103"),
    ("919-555-0103 / 919-555-0177", "SMS", "+19195550103,+12125550188"),
    ("447700900123@s.whatsapp.net", "SMS", "+44 7700 900177 - 07700 900123"),
    # the second cut short
    ("919-555-0102/0103", "SMS", "+19195550103"),
    ("919-555-0102 or 03", "SMS", "+19195550103"),
    ("(919) 555-0102/3", "SMS", "+19195550103"),
    ("919-555-0101, 0102 & 0103", "SMS", "+19195550103"),
    ("0151 12340001/02", "SMS", "+4915112340002"),
    ("0151 12340001/02/03/04", "SMS", "+4915112340004"),
    # words and letters anywhere
    ("Cell 919-555-0103 @work", "SMS", "+19195550103"),
    ("919-555-0177 @home, 919-555-0103 @work", "SMS", "+19195550103"),
    ("@work 919-555-O1O3", "SMS", "+19195550103"),
    ("Alex <9195550103@s.whatsapp.net>", "SMS", "+19195550103"),
    ("mailto:9195550103@vtext.com", "SMS", "+19195550103"),
    ("c9195550103", "SMS", "+19195550103"),
    ("Mob07700900123", "SMS", "+447700900123"),
    ("(919) 555 (cell) 0103", "SMS", "+19195550103"),
    ("919x555x0103", "SMS", "+19195550103"),
    ("alex5550103", "SMS", "+19195550103"),
    # letters for digits, as they look alike and as a keypad gives them
    ("919-555-O1O3", "SMS", "+19195550103"),
    ("9l9-555-0I03", "SMS", "+19195550103"),
    ("919-555-CASH", "SMS", "+19195552274"),
    ("800-FLOWERS", "SMS", "+18003569377"),
    ("(800) 356-9377", "SMS", "800-FLOWERS"),
    # an account whose own id has more in front of it
    ("(919) 555-0103", "WhatsApp", "whatsapp:19195550103@s.whatsapp.net"),
    ("(919) 555-0103", "SMS", "n19195550103"),
    # Brazil: WhatsApp keeps an older mobile number, without its first 9
    ("(31) 91234-0002", "WhatsApp", "553112340002@s.whatsapp.net"),
    ("5531912340002@s.whatsapp.net", "WhatsApp", "553112340002@s.whatsapp.net"),
    # Qatar has since put one digit before each number, Benin and Ivory Coast two
    ("9745550103@s.whatsapp.net", "SMS", "+97455550103"),
    ("22997120002@s.whatsapp.net", "SMS", "+2290197120002"),
    ("22507120002@s.whatsapp.net", "SMS", "+2250707120002"),
    # the 8 dialled at home, kept after Russia's code, the only whole number's of one digit
    ("tel:+7(8)916-123-00-02", "SMS", "+79161230002"),
    ("79161230002@s.whatsapp.net", "SMS", "+789161230002"),
    # Argentina: a 9 in front from abroad, a 15 inside at home
    ("5491112340002@s.whatsapp.net", "SMS", "+54111512340002"),
]


@pytest.mark.parametrize(("saved", "app", "ident"), MAY_BE)
def test_a_number_that_may_be_the_saved_one_is_read(saved: str, app: str, ident: str) -> None:
    v, (r,) = verdict(case(saved, app=app, ident=ident), AT_MOST, ClaimType.COUNT, AT_MOST_ROW)
    assert r.outcome is OPEN, text(r)
    assert v.verdict is Verdict.UNPROVEN


@pytest.mark.parametrize(
    ("saved", "app", "ident"),
    [
        ("(919) 555-0104", "Native Messages", "9195550103"),
        ("07700 900124", "SMS", "+447700900123"),
        ("555-0104", "SMS", "+19195550103"),
        # two area codes with one local number
        ("(212) 555-0103", "SMS", "+19195550103"),
        ("(212) 555-0103", "WhatsApp", "19195550103@s.whatsapp.net"),
        ("(212) 555-0103", "WhatsApp", "19195550103:12@s.whatsapp.net"),
        ("12125550103@s.whatsapp.net", "WhatsApp", "+19195550103"),
        ("212/555-0103", "SMS", "+19195550103"),
        # the next number of a block
        ("0151/12340003", "SMS", "+4915112340002"),
        ("0049 151 1234 0003", "Native Messages", "+49 151 1234 0002"),
        # a WhatsApp group's id begins with its maker's number, and "@lid" hides a person's
        ("(919) 555-0103", "WhatsApp", "19195550103-1612345678@g.us"),
        ("(919) 555-0103", "WhatsApp", "9195550103@lid"),
        ("50103", "SMS", "+19195550103"),  # a short code
        # two whole numbers of two countries, or of two operators, that end alike
        ("12125550111@s.whatsapp.net", "SMS", "+442075550111"),
        ("447700900123@s.whatsapp.net", "SMS", "+447800900123"),
        ("447700900123@s.whatsapp.net", "WhatsApp", "447800900123:12@s.whatsapp.net"),
        ("3545550103@s.whatsapp.net", "SMS", "+2343545550103"),
        # an area code and an exchange alone
        ("919-555", "SMS", "+1 919-555-0103"),
        # a user name whose letters stand on the keys of the number, and "s.whatsapp.net"
        ("(919) 555-2274", "Telegram", "jjjcash"),
        ("(919) 942-8727", "WhatsApp", "19195550103@s.whatsapp.net"),
    ],
)
def test_another_number_or_name_is_not_read_as_the_saved_one(
    saved: str, app: str, ident: str
) -> None:
    conn = case(saved, app=app, ident=ident)
    r = count(conn)  # no confirmed link says whose it is, and nothing says it is the saved one
    assert r.outcome is OPEN and "-> also" not in r.detail, text(r)
    r = count(someone_elses(conn, SAVED))
    assert r.outcome is PASS, text(r)


@pytest.mark.parametrize(
    ("app", "ident"),
    [
        ("Instagram", "4519555010355"),
        ("Discord", "417382915555550103"),
        ("Snapchat", "ab5550103cd"),
        ("Signal", "1f0e8a42-77b1-4c6d-9e0f-aa1115550103"),
    ],
)
def test_so_is_an_id_that_happens_to_hold_its_last_seven_digits(app: str, ident: str) -> None:
    """The price of reading a number however it is written: an app's own id may hold the seven
    digits of a saved number by chance (`WrittenNumber.may_be`), and the claim then stays open."""
    r = count(case(app=app, ident=ident))
    assert r.outcome is OPEN, text(r)


def test_the_line_says_where_two_spellings_only_may_be_one_number() -> None:
    r = count(case("07700 900123", ident="+447700900123"))
    assert (
        f'"{NAME}" -> also tel +447700900123 (saved contact {CONTACT}, whose number may be this '
        "one). 1 message is with tel +447700900123. "
    ) in r.detail
    # bare digits on a phone's own app are the number
    r = count(case(app="Native Messages", ident="9195550103"))
    assert f"-> also native messages 9195550103 (saved contact {CONTACT}). " in r.detail


def test_only_the_app_the_claim_names_is_read() -> None:
    r = count(case(), channels=["WhatsApp"])
    assert r.outcome is PASS, text(r)
    r = count(case(app="WhatsApp", ident="19195550103@s.whatsapp.net"), channels=["WhatsApp"])
    assert r.outcome is OPEN, text(r)


def test_the_phones_own_number_saved_under_the_name_is_nobody_elses() -> None:
    conn = case("(212) 555-0100")
    assert "-> also" not in count(conn).detail
    r = count(someone_elses(conn, SAVED))
    assert r.outcome is PASS, text(r)


# ---------------------------------------------------------------- the name in other letters


@pytest.mark.parametrize("shown", ["ALEX SOKOLOV", "alex sokolov", "Alex  Sokolov "])
def test_an_account_that_shows_the_name_in_other_letters_is_read_the_same_way(shown: str) -> None:
    conn = case(None)
    conn.execute("UPDATE accounts SET display_name = ? WHERE id = ?", (shown, SAVED))
    r = count(conn)
    assert r.outcome is OPEN, text(r)
    assert f'"{NAME}" -> also tel +19195550103 (account name in p1).' in r.detail
    assert count(conn, 3).outcome is PASS
    conn.execute("UPDATE accounts SET display_name = 'Alexa Sokolov' WHERE id = ?", (SAVED,))
    assert "-> also" not in count(conn).detail
    assert count(someone_elses(conn, SAVED)).outcome is PASS


def test_so_is_the_one_other_person_of_a_chat_called_so() -> None:
    conn = case(None)
    conn.execute("UPDATE threads SET title = 'ALEX SOKOLOV' WHERE id = 't2'")
    r = count(conn)
    assert r.outcome is OPEN, text(r)
    assert f'"{NAME}" -> also tel +19195550103 (participant of thread t2).' in r.detail
    # a group's name is nobody's
    conn.execute(
        "INSERT INTO accounts VALUES ('a:third', 'p1', 'x', NULL, 'SMS', '+19195550177', NULL)"
    )
    conn.execute("INSERT INTO message_recipients VALUES ('m:s1', 'a:third', NULL)")
    assert "-> also" not in count(conn).detail
    assert count(someone_elses(conn, SAVED, "a:third")).outcome is PASS


# ---------------------------------------------------------------- the side a count is about


def test_a_count_of_what_the_account_sent_counts_the_saved_number_too() -> None:
    sent = {"account_ids": [SHOWN], "sent_by": [SHOWN]}
    alone = someone_elses(case(None), SAVED)
    assert count(alone, 1, **sent).outcome is PASS  # m:in, and nothing else that day
    r = count(case(), 1, **sent)
    assert r.outcome is OPEN and "m:s1" in r.record_ids, text(r)
    # what the phone's user sent is not the other number's
    r = count(case(), 1, sent_by=[DANA])
    assert r.outcome is PASS, text(r)


# ---------------------------------------------------------------- one account or two


def two_names(saved: str | None = "(919) 555-0103", second: str = "Lex") -> sqlite3.Connection:
    """Two WhatsApp accounts, shown as "Alex Sokolov" and "Lex"; the contact list saves the first
    name with `saved` (Lex's number, unless told otherwise)."""
    conn = case(saved, app="WhatsApp", ident="19195550103@s.whatsapp.net")
    conn.execute("UPDATE accounts SET display_name = ? WHERE id = ?", (second, SAVED))
    return conn


def same(conn: sqlite3.Connection):
    return check(conn, "same_account", handles=[NAME, "Lex"], channels=["WhatsApp"])


def test_two_names_are_not_two_accounts_where_one_is_saved_for_the_other() -> None:
    r = same(two_names())
    assert r.outcome is OPEN, text(r)
    assert (
        f'"{NAME}" -> also whatsapp 19195550103@s.whatsapp.net (saved contact {CONTACT}).'
        in r.detail
    )
    assert same(two_names(None)).outcome is FAIL


def test_two_names_stay_two_accounts_where_the_saved_number_is_neither() -> None:
    conn = two_names("(919) 555-0177")
    conn.execute(
        "INSERT INTO accounts VALUES ('a:third', 'p1', 'x', NULL, 'WhatsApp',"
        " '19195550177@s.whatsapp.net', NULL)"
    )
    r = same(conn)
    assert r.outcome is FAIL, text(r)


def test_one_account_is_not_certain_where_a_name_is_saved_with_another() -> None:
    conn = two_names()
    # "Lex" titles the chat with the account shown as "Alex Sokolov"
    conn.execute("UPDATE accounts SET display_name = NULL WHERE id = ?", (SAVED,))
    conn.execute("UPDATE threads SET title = 'Lex' WHERE id = 't1'")
    r = same(conn)
    assert r.outcome is OPEN, text(r)
    conn.execute("DELETE FROM contacts")
    assert same(conn).outcome is PASS


# ---------------------------------------------------------------- an account named with its app


def by_app(conn: sqlite3.Connection, name: str = NAME):
    """The parts made of a claim whose account the model names by its shown name and its app."""
    words = (
        f"On March 20, 2026, on dev:p1, DANA KOWALSKI and {name} exchanged at most two WhatsApp"
        " messages."
    )
    row = AT_MOST_ROW | {
        "handles": [],
        "accounts": [{"as_written": name, "app": "WhatsApp"}],
        "channels": ["WhatsApp"],
    }
    return filled(conn, words, ClaimType.COUNT, row)[1:]


@pytest.mark.parametrize("saved", [*WRITTEN, "+1 919-555-0103", "19195550103@s.whatsapp.net"])
def test_the_name_of_an_account_is_refused_where_another_is_saved_by_it(saved: str) -> None:
    """The claim names no number, so which of the two it means is not known, as where two accounts
    show the name."""
    made, why = by_app(case(saved, app="WhatsApp", ident="19195550103@s.whatsapp.net"))
    assert not made
    assert (
        f"'{NAME}' is the name of 2 WhatsApp accounts, also whatsapp 19195550103@s.whatsapp.net "
        f"(saved contact {CONTACT}); which one the claim means is not known" in why
    ), why


def test_so_is_one_another_account_shows_in_other_letters() -> None:
    conn = case(None, app="WhatsApp", ident="19195550103@s.whatsapp.net")
    conn.execute("UPDATE accounts SET display_name = 'ALEX SOKOLOV' WHERE id = ?", (SAVED,))
    made, why = by_app(conn)
    assert not made and "is the name of 2 WhatsApp accounts" in why, why


@pytest.mark.parametrize(
    "conn",
    [
        case(None, app="WhatsApp", ident="19195550103@s.whatsapp.net"),  # not saved
        case("(919) 555-0103"),  # on another app than the claim names
        case("(919) 555-0102"),  # the number of the account that shows the name
        case("(212) 555-0100"),  # the phone's own
    ],
    ids=["not saved", "another app", "its own number", "the phone's own"],
)
def test_the_name_of_one_account_still_finds_it(conn) -> None:
    (made,), why = by_app(conn)
    assert made.params.account_ids == (SHOWN,), why


# ---------------------------------------------------------------- words said on a call


def test_a_call_with_the_saved_number_may_be_where_the_words_were_said() -> None:
    """ "DANA KOWALSKI told Alex Sokolov (quote)": typed to the account of the name on another day,
    and the log holds a call that day with the number the contact list saves for the name."""
    words = 'On March 20, 2026, DANA KOWALSKI told Alex Sokolov, "see you".'
    said = {"people": ["DANA KOWALSKI"], "quoted_text": "see you"}
    rows = (
        {"template_id": "sender", **said},
        {"template_id": "record_time", **said, "handles": [NAME], "window": AT_MOST_ROW["window"]},
    )

    def told(saved: str | None):
        conn = case(saved, app="Phone")
        conn.execute("UPDATE messages SET sender_account_id = ?, direction = 'outgoing'"
                     " WHERE id = 'm:early'", (OWN_WA,))  # fmt: skip
        conn.execute("UPDATE message_recipients SET account_id = ? WHERE message_id = 'm:early'",
                     (SHOWN,))  # fmt: skip
        conn.execute(
            "INSERT INTO calls (id, source_id, locator, device_id, app, from_account_id,"
            " to_account_id, direction, ts_utc, duration_s) VALUES ('c:1', 'p1', 'x', 'dev:p1',"
            " 'Phone', ?, ?, 'outgoing', '2026-03-20T18:00:00Z', 90)",
            (OWN, SAVED),
        )
        return conn

    v, results = verdict(told(None), words, ClaimType.COMMUNICATION, *rows)
    assert v.verdict is Verdict.CONTRADICTED, [text(r) for r in results]
    _, made, why = filled(told("(919) 555-0103"), words, ClaimType.COMMUNICATION, *rows)
    assert not made
    assert "the words may have been said on a call" in why and "(c:1)" in why


# ---------------------------------------------------------------- a name only the contacts hold


@pytest.mark.parametrize("saved", [*WRITTEN, "alex@example.com"])
def test_a_name_only_the_contact_list_holds_is_not_said_to_match_nothing(saved: str) -> None:
    conn = case(saved)
    conn.execute("UPDATE accounts SET display_name = NULL")
    r = count(conn)
    assert r.outcome is OPEN
    assert (
        f'"{NAME}" matched no account, thread or sender. Only the contact list has it: {CONTACT} '
        f"({saved})." in r.detail
    ), r.detail
    conn.execute("DELETE FROM contacts")
    assert f'"{NAME}" matched no account, thread, sender or contact.' in count(conn).detail


def test_a_contact_with_no_number_is_said_to_have_none() -> None:
    conn = case(" ")
    conn.execute("UPDATE accounts SET display_name = NULL")
    assert f"Only the contact list has it: {CONTACT} (no number or id)." in count(conn).detail


def test_each_account_is_read_once_however_many_numbers_a_name_is_saved_with(monkeypatch) -> None:
    conn = case()
    conn.executemany(
        "INSERT INTO accounts VALUES (?, 'p1', 'x', NULL, 'SMS', ?, NULL)",
        [(f"a:{i}", f"+1704555{i:04}") for i in range(500)],
    )
    conn.executemany(
        "INSERT INTO contacts (id, source_id, locator, name, identifier)"
        " VALUES (?, 'p1', 'x', ?, ?)",
        [(f"contact:p1:{i}", NAME, f"0151/123{i:05}") for i in range(100, 130)],
    )
    read, compared = [], []
    seen, may_be = _common.written_number, _common.WrittenNumber.may_be
    monkeypatch.setattr(_common, "written_number", lambda ident: read.append(ident) or seen(ident))
    monkeypatch.setattr(
        _common.WrittenNumber, "may_be", lambda a, b: compared.append(a) or may_be(a, b)
    )
    with _common.reads_kept(conn):  # as the pipeline checks a claim
        assert count(conn).outcome is OPEN
        assert count(conn, 3).outcome is PASS
    # 504 accounts and 31 saved numbers, and the few accounts of the name against each other
    assert len(read) < 560, len(read)
    assert len(compared) < 20, len(compared)


def test_two_numbers_that_may_be_one_share_a_part() -> None:
    """What the quick test leaves out may not be one: numbers of a few people, each written in
    ways that differ, compared two by two."""
    said = [saved for saved, _, _ in MAY_BE] + [ident for _, _, ident in MAY_BE] + ["0000000"]
    numbers = [_common.written_number(x) for x in said]
    may = [(a, b) for a, b in itertools.product(numbers, repeat=2) if a.may_be(b)]
    assert len(may) > 4 * len(numbers)
    assert all(a.parts & b.parts for a, b in may)
    # and it leaves out most others
    near = sum(bool(a.parts & b.parts) for a, b in itertools.product(numbers, repeat=2))
    assert near < 2 * len(may), (near, len(may))

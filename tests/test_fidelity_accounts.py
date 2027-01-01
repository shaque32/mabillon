"""Accounts a file shows by a name only, accounts several people use, and records that write one
side: what the pages say of them, as the citation tracer reads it.

The case is the synthetic case01 with a few made-up rows added before its audit.
"""

from __future__ import annotations

import html
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from core import pipeline
from core.db import connect
from core.identity.links import _an_id as product_id
from core.review import actions
from eval import run_pipeline
from eval.fidelity import trace_citations as tc
from eval.fidelity.case_accounts import Accounts, _apps_number
from eval.fidelity.case_facts import by_name_only
from eval.fidelity.check_counts import Counts
from eval.fidelity.check_totals import Totals
from eval.fidelity.page_tree import parse
from eval.fidelity.read_leads import _NOTES, _OWNERS, _lead, _note_holds, _owners, _several
from eval.fidelity.read_words import PageReader
from eval.pipeline_fakes import fake_components
from ui.app import App, Request

ZONES = {"item1": "America/New_York", "item2": "America/New_York"}
HOST = {"host": "127.0.0.1:8765"}
ME = "expert:Test Expert"
ROWS = [f"acct:item1:Viber:name:row:Calls!{n}:Kay R" for n in (902, 903, 904)]
CHATS = [f"acct:item1:Viber:name:chat{n}:Lee M" for n in (1, 2)]
BLANK = "call:item1:blank"


@pytest.fixture(scope="module")
def case(tmp_path_factory) -> tuple[Path, dict[str, str], dict[str, str]]:
    """The case, its pages by name, and who is who in it."""
    db = tmp_path_factory.mktemp("accounts") / "case01.db"
    run_pipeline.build_case("case01", db).close()
    c = connect(db)
    for i in (*ROWS, *CHATS):
        name = i.rsplit(":", 1)[1]
        c.execute(
            "INSERT INTO accounts VALUES (?, 'item1', ?, NULL, 'Viber', ?, ?)",
            (i, i.split(":name:")[1], name, name),
        )
    (phone, mine), *_ = c.execute(
        "SELECT device_id, id FROM accounts WHERE device_id = 'dev:item1'"
    ).fetchall()
    call = "INSERT INTO calls VALUES (?, 'item1', ?, ?, ?, ?, ?, ?, ?, 0, ?, 60, NULL)"
    for n, i in enumerate((*ROWS, *CHATS)):
        at = f"2026-05-0{n + 1}T15:00:00Z"
        row = (f"call:item1:k{n}", f"Calls!{902 + n}", phone, "Viber", i, mine, "incoming", at, at)
        c.execute(call, row)
    me = c.execute("SELECT person_id FROM stipulations WHERE subject_id = 'dev:item1'").fetchone()
    other = c.execute(
        "SELECT id FROM accounts WHERE source_id = 'item1' AND device_id IS NULL"
        " AND id NOT LIKE '%:name:%' ORDER BY id"
    ).fetchone()
    at = "2026-05-09T15:00:00Z"
    c.execute(call, (BLANK, "Calls!990", phone, "Phone", None, other[0], "outgoing", at, at))
    kay = actions.add_person(c, "Kay Rowan", ME)
    lee = actions.add_person(c, "Lee Moss", ME)
    actions.link_account(c, ROWS[0], kay, ME, "Their own calls.")
    actions.link_account(c, CHATS[0], lee, ME, "Their own chat.")
    actions.link_account(c, other[0], kay, ME, "Shared.")
    actions.link_account(c, other[0], lee, ME, "Shared.")
    c.commit()
    pipeline.run_audit(c, fake_components(accept=False))
    c.commit()
    c.close()
    app = App(str(db), expert="Test Expert", port=8765)

    def get(path: str) -> str:
        return app.handle(Request("GET", path, {}, dict(HOST))).text

    pages = {"report.html": get("/report/read"), "identities.html": get("/identities")}
    who = {"me": me[0], "kay": kay, "lee": lee, "mine": mine, "other": other[0]}
    return db, pages, who


@pytest.fixture(scope="module")
def reader(case) -> PageReader:
    r = tc.page_reader(case[0], ZONES)
    assert r is not None
    return r


def _faults(r: PageReader, name: str, page: str) -> Counter:
    kind = name.removesuffix(".html")
    return Counter((f.kind, f.shown, f.should) for f in r.read(kind, name, page, None))


def _link_lines(faults: Counter) -> list[str]:
    return [x for _, *said in faults for x in said if "Who uses an account is" in x]


# ---------------------------------------------------------------- shown by a name only


@pytest.mark.parametrize(
    ("aid", "ident", "shown", "right"),
    [
        ("acct:a:Viber:name:t1:Kay R", "Kay R", "Kay R", True),
        ("acct:a:Viber:name:t1:Kay R", "Kay R", " Kay R ", True),
        ("acct:a:Viber:Kay R", "Kay R", "Kay R", False),  # the file writes it as an identifier
        ("acct:a:Viber:name:t1:Kay R", "Kay R", "Kay", False),
        ("acct:a:Viber:name:t1:+1 212 555 0101", "+1 212 555 0101", "+1 212 555 0101", False),
        ("acct:a:Viber:name:t1:kay@x.org", "kay@x.org", "kay@x.org", False),
        ("acct:a:Viber:name:t1:22000", "22000", "22000", True),  # a short number may be a name
    ],
)
def test_which_accounts_a_file_shows_by_a_name_only(aid, ident, shown, right):
    assert by_name_only(aid, ident, shown) is right


def test_one_name_in_two_chats_is_two_accounts_and_one_in_the_call_log_is_one(reader):
    one = reader.people.one
    assert len({one(x) for x in CHATS}) == 2
    assert len({one(x) for x in ROWS}) == 1
    assert reader.people.covers(CHATS[0]) == ""


def test_the_report_says_an_account_is_shown_by_name_and_what_its_link_covers(case, reader):
    page = case[1]["report.html"]
    covers = re.search(r"It covers (all 3 calls that Viber in \S+ shows only as )", page)
    assert covers is not None
    assert f"(shown by name only, {ROWS[0]})" in page
    drawn = _faults(reader, "report.html", page)
    assert not _link_lines(drawn)
    for was, now in (
        ("It covers all 3 calls", "It covers all 2 calls"),
        ("It covers all 3 calls", "It covers all 3 messages"),
        (covers[0], covers[0].replace("Viber", "Signal")),
        (f" (shown by name only, {ROWS[0]})", ""),
        (f"(shown by name only, {ROWS[0]})", f"(shown by name only, {CHATS[0]})"),
        (f" (shown by name only, {CHATS[0]})", ""),
    ):
        assert page.count(was) == 1, was
        new = _faults(reader, "report.html", page.replace(was, now)) - drawn
        assert new and {k for k, _, _ in new} <= tc.MISMATCH, now


def test_each_account_in_the_list_is_named_as_the_app_names_it(case, reader):
    """The app's own list to choose from: its page as a whole has parts the reader does not know
    here (a notice that a person's accounts were not looked for)."""
    page = html.unescape(case[1]["identities.html"])
    options = dict(re.findall(r"<option value='(acct:[^']*)'[^>]*>([^<]*)<", page))
    held = Accounts(reader).of.values()
    assert sum(":name:" in x for x in options) == 3  # the calls of one name are one account
    assert {a.ids[0] for a in held} == set(options)
    for a in held:
        assert re.match(rf"{re.escape(a.label)}(?: \(the| ·|$)", options[a.ids[0]]), a.label


# ---------------------------------------------------------------- what other explanations say


def _claim(*people: str) -> SimpleNamespace:
    day = {"raw": "that day", "tz": "UTC"}
    day |= {"start_utc": "2026-05-09T00:00:00Z", "end_utc": "2026-05-09T23:59:59Z"}
    params = {"channels": ["Signalgram"], "window": day, "person_ids": list(people)}
    return SimpleNamespace(assumptions=[SimpleNamespace(params=params)], checks=[], items=[])


def test_a_record_that_writes_one_side_is_the_phone_owners_only_where_that_is_confirmed(
    case, reader
):
    who, f = case[2], reader.facts.recs[BLANK]
    assert _owners(reader, _claim(who["me"], who["kay"]), f)
    assert not _owners(reader, _claim(who["kay"]), f)  # the claim is not about the owner
    owners = reader.people.owners
    for held in ({who["me"], who["lee"]}, set()):  # two owners, or none confirmed
        reader.people.owners = owners | {"dev:item1": held}
        assert not _owners(reader, _claim(who["me"], who["kay"]), f)
    reader.people.owners = owners


@pytest.mark.parametrize("written", [True, False])
def test_the_lead_must_say_so_of_that_record_and_of_no_other(case, reader, monkeypatch, written):
    who = case[2]
    f = reader.facts.recs[BLANK if not written else "call:item1:k0"]
    claim = _claim(who["me"], who["kay"])
    claim.assumptions[0].params["window"]["start_utc"] = "2026-05-01T00:00:00Z"
    monkeypatch.setattr(PageReader, "claim_at", lambda *_: claim)
    monkeypatch.setattr("eval.fidelity.read_leads._several", lambda *_: False)
    said = f"A call on {f.app}, 60 s A call between the same people inside that day, outside"
    said += " Signalgram."
    when = reader.facts.when(f)
    tail = f"{when} (printed {f.raw}) · item1 {f.locator} · {f.id} · observed record, local time"
    faults: list[tuple] = []
    monkeypatch.setattr(reader, "fault", lambda *x: faults.append(x))
    for owners in (True, False):
        faults.clear()
        line = f"{said}{f' {_OWNERS}' if owners else ''} {tail} derived"
        _lead(reader, parse(f"<li>{line}</li>").kids[0])
        assert (not faults) is (owners is not written), (line, faults)


def test_several_users_are_said_where_a_shared_account_is_all_that_shows_a_person(case, reader):
    who, f = case[2], reader.facts.recs[BLANK]
    assert reader.people.users(who["other"]) >= {who["kay"], who["lee"]}
    assert _several(reader, _claim(who["me"], who["kay"]), f)
    assert not _several(reader, _claim(who["me"]), f)
    plain = "A call between the same people inside that day, outside Signalgram."
    shared = plain.replace(
        "the same people", "accounts of the same people, one with several users,"
    )
    for people, note, right in (
        (("me", "kay"), shared, True),
        (("me", "kay"), plain, False),
        (("me",), shared, False),
        (("me",), plain, True),
    ):
        m = _NOTES["elsewhere"].fullmatch(note)
        assert m is not None
        claim = _claim(*(who[x] for x in people))
        assert _note_holds(reader, claim, f.id, "record", "elsewhere", m) is right  # type: ignore[arg-type]


def test_the_counts_take_a_record_that_leaves_the_owners_side_blank(case):
    """How many records a lead says two people have: such a call counts between them."""
    db, _, who = case
    totals = Totals(Counts(db, ZONES), re.compile("x^"))

    def held(*people: str) -> bool:
        return BLANK in {r.id for r, _ in totals._between({"person_ids": list(people)})}

    assert held(who["me"], who["kay"]) and held(who["kay"], who["me"])
    assert not held(who["kay"], who["lee"])  # neither is the phone's owner
    assert not held("person:dev:item2:owner", who["lee"])  # that call is on another phone


@pytest.mark.parametrize(
    ("title", "wrote"),
    [
        ("0:1:6787436503258760198:6874298119962887173", True),
        ("6874298119962887173_6787436503258760198", True),
        ("340282366841710301244258692348146751210", True),
        ("6874298119962887173 \N{MONEY BAG}", False),
        ("007", False),
        ("Kim 2", False),
        ("555-0104", False),  # no one in the conversation has it
        ("+1 (212) 555-0111", False),
        ("12125550111", True),  # the number of one of them
        ("", False),
    ],
)
def test_a_number_an_app_gave_a_conversation_names_nobody(title, wrote) -> None:
    there = ["6787436503258760198", "6874298119962887173", "12125550111"]
    assert _apps_number(title, there) is wrote
    assert product_id(title, there) is wrote or not title

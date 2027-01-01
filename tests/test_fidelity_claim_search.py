"""The citation checker on what the claim search shows and on an examiner's decisions about it
(eval/fidelity/read_search.py, search_log.py, search_counts.py, plant_parts.py).

A checker that passes a page proves nothing until it has failed one. So each kind of fault is
planted on pages the app draws, and the case itself is changed under a page and a log that still
agree with each other. On synthetic case01 with a scripted model; no model runs."""

from __future__ import annotations

import html
import json
import random
import re
import shutil
import sqlite3
from pathlib import Path

import pytest

from core.audit.claim_answer import AnswerCheck
from core.contracts import PartFinding, Verdict
from core.review.actions import add_person, answer_same_event, override_verdict
from core.review.redecide import redecide
from eval import run_pipeline as rp
from eval.fidelity import plant_parts as pp
from eval.fidelity import read_search
from eval.fidelity import trace_citations as tc
from eval.fidelity.case_words import as_written
from eval.fidelity.check_totals import Totals
from eval.fidelity.original_fields import concluded
from eval.fidelity.read_search import parts_rows
from eval.fidelity.search_counts import in_words
from tests.test_claim_search import ASK, EXAMINER, GOOD, MSG, _kept, _run, part
from tests.test_parts_of_claim import (
    ACCEPT,
    OWN,
    REJECT,
    WHY,
    _two_records,
    accept_all,
    card,
    decide,
)
from ui.app import App, Request

ZONES = {"item1": "America/New_York", "item2": "America/New_York"}
HOST = {"host": "127.0.0.1:8765"}
FILTERS = [
    {},
    {"with": "northstar", "after": "2026-03-10", "before": "2026-03-14 16:30"},
    {"text": "meet|bag", "phone": "item1", "newest": "yes"},
    {"min_seconds": "60", "kind": "voicemail", "page": "2"},
    {"colour": "red"},
]


def _odd(prompt: str) -> str:
    """Searches in every form a step prints: a filter that does not exist, a page past the last,
    a record that is not there, the newest first."""
    if "round 1 " in prompt:
        searches = [{"search": "messages", "filters": x} for x in FILTERS]
        searches.append({"search": "around", "filters": {"record": MSG, "n": "2"}})
        return json.dumps({"searches": searches[:6]})
    return json.dumps(GOOD)


def _some(conn) -> None:  # noqa: ANN001
    decide(conn, 1, ACCEPT, "Read it.")
    decide(conn, 3, REJECT)
    decide(conn, 2, OWN, WHY, says=PartFinding.OPEN)


def _supported(conn) -> None:  # noqa: ANN001
    accept_all(conn)
    redecide(conn, EXAMINER)


def _contradicted(conn) -> None:  # noqa: ANN001
    decide(conn, 3, ACCEPT)
    decide(conn, 1, OWN, "It was sent the day after.", says=PartFinding.DIFFERS)
    redecide(conn, EXAMINER)


def _overruled(conn) -> None:  # noqa: ANN001
    """The verdict is another by hand; what was found on each part stays as it was."""
    _supported(conn)
    override_verdict(conn, "C05", Verdict.CONTRADICTED, EXAMINER, "My own reading of it.")


def _whose(prompt: str) -> str:
    """A part that waits for whose account it is, of somebody the case does not have."""
    if "round 1 " in prompt:
        return json.dumps(ASK)
    ties = {"account": "Telegram 5551234", "person": "northstar", "because": f"in {MSG}"}
    first, _, last = GOOD["answer"]["parts"]
    cited = ((MSG, "need 2 more by friday"),)
    asks = part("to @northstar", "confirm", cited, confirm=ties, why="It went to that account.")
    return json.dumps({"answer": {"parts": [first, asks, last]}})


def _named_since(conn) -> None:  # noqa: ANN001
    for i in (1, 2, 3):
        decide(conn, i, ACCEPT)
    add_person(conn, "Northstar", EXAMINER)
    assert [p.outdated for p in card(conn).parts] == [False, True, False]


def _one_event(conn) -> None:  # noqa: ANN001
    for i in (1, 2, 3):
        decide(conn, i, ACCEPT)
    parts = [p.read.id for p in card(conn).parts]
    answer_same_event(conn, "C05", parts, True, EXAMINER, "One deal.")
    redecide(conn, EXAMINER)


STATES = {
    "undecided": ((), lambda conn: None),
    "some decided": ((), _some),
    "supported": ((), _supported),
    "contradicted": ((), _contradicted),
    "decided since the verdict": ((), accept_all),
    "overruled": ((), _overruled),
    "whose account": ((_whose, ["C05"]), lambda conn: None),
    "named since": ((_whose, ["C05"]), _named_since),
    "one event": ((_two_records, ["C05"]), _one_event),
    "odd searches": ((_odd,), lambda conn: None),
    "no answer": ((lambda prompt: "{}",), lambda conn: None),
}


class Drawn:
    def __init__(self, db: Path) -> None:
        self.db = db
        app = App(str(db), "Dana Reyes", 8765, model_check=None)

        def get(path: str, **q: str) -> str:
            return str(app.handle(Request("GET", path, dict(q), dict(HOST))).text)

        self.pages = {"claim_C05.html": get("/claim", id="C05"), "report.html": get("/report/read")}

    def faults(self, name: str, text: str, db: Path | None = None) -> set[tuple[str, str, str]]:
        kind, _, cid = name.removesuffix(".html").partition("_")
        r = tc.page_reader(db or self.db, ZONES)
        return {(x.where, x.shown, x.should) for x in r.read(kind, name, text, cid or None)}


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):  # noqa: ANN001, ANN201
    folder, done = tmp_path_factory.mktemp("searched"), {}

    def state(name: str) -> Drawn:
        if name not in done:
            db = folder / f"{name}.db"
            conn = rp.build_case("case01", db)
            _kept(conn)
            with_, then = STATES[name]
            _run(conn, *with_)
            then(conn)
            conn.commit()
            conn.close()
            done[name] = Drawn(db)
        return done[name]

    return state


def _of_the_search(faults: set[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    # the case's phones are Excel workbooks, whose rows this checker does not read: a place in one
    # is the only thing it cannot follow on the card
    return [x for x in sorted(faults) if "cs-parts" in x[0] and "Excel" not in x[1] + x[2]]


@pytest.mark.parametrize("name", STATES)
def test_each_line_the_search_shows_is_read(drawn, name):  # noqa: ANN001
    d = drawn(name)
    text = d.pages["claim_C05.html"]
    assert pp.searched(text)
    assert _of_the_search(d.faults("claim_C05.html", text)) == []


def _table(text: str) -> list[list[str]]:
    """The report's table of the parts a verdict rests on, cell by cell."""
    table = text.split("The parts of the claim this verdict rests on", 1)[1].split("</table>")[0]
    rows = re.findall(r"<tr>(<td.*?)</tr>", table, flags=re.S)
    return [[_bare(x) for x in re.findall(r"<td.*?</td>", row, flags=re.S)] for row in rows]


def _bare(text: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\W+", " ", text).strip()


@pytest.mark.parametrize("name", ["supported", "contradicted", "overruled", "one event"])
def test_the_reports_table_of_parts_is_the_one_the_log_gives(drawn, name):  # noqa: ANN001
    """The rows alone: the reader leaves the rest of a stand-in case's report unread."""
    d = drawn(name)
    r = tc.page_reader(d.db, ZONES)
    want = [[_bare(x) for x in row] for row in parts_rows(r, r.words.claims["C05"])]
    assert _table(d.pages["report.html"]) == want
    said = " ".join(x for row in want for x in row)
    assert ("named by the expert" in said) is (name in ("supported", "overruled"))
    assert ("differs" in said) is (name == "contradicted")


@pytest.mark.parametrize(
    ("name", "true", "false"),
    [
        ("supported", "the expert&#x27;s own word", "no record"),
        ("named since", "This part needs a new decision.", ""),
        ("named since", "That one no longer counts.", "That one still counts."),
        ("whose account", "Waits for you to confirm", "Waits for no one to confirm"),
    ],
)
def test_a_part_an_expert_settled_is_shown_as_the_log_has_it(drawn, name, true, false):  # noqa: ANN001
    d, page = drawn(name), "claim_C05.html"
    text = d.pages[page]
    assert true in text
    assert not any(html.unescape(true) in x[1] for x in d.faults(page, text))
    assert d.faults(page, text.replace(true, false, 1)) - d.faults(page, text)


@pytest.mark.parametrize("name", ["undecided", "some decided", "one event", "contradicted"])
def test_an_answer_code_now_refuses_is_listed_and_never_taken_on_trust(drawn, monkeypatch, name):  # noqa: ANN001
    """Nothing stored says why today's checks refuse an answer that stood. Where the checks are
    those that took it, they cannot: the page's line is untrue. Where they are others, the line is
    read, the claim is listed, and the page may offer no decision on it."""
    d, page = drawn(name), "claim_C05.html"
    with monkeypatch.context() as m:
        m.setattr(AnswerCheck, "problems", lambda *a: ["it says more than its records do"])
        text = Drawn(d.db).pages[page]
    assert pp.STOPPED in text
    assert any("no longer counts" in x[1] for x in d.faults(page, text))

    monkeypatch.setitem(read_search.ANSWER_CHECKS, "record_search", "99.0.0")
    r = tc.page_reader(d.db, ZONES)
    faults = {(x.where, x.shown, x.should) for x in r.read("claim", page, text, "C05")}
    assert _of_the_search(faults) == []
    rests = {"one event": "supported", "contradicted": "contradicted"}.get(name)
    assert r.refused == {f"C05: {rests}, and the verdict rests on it" if rests else "C05"}
    asks = d.pages[page]  # the same page with its forms, as an answer that stands has them
    wrong = asks.replace("<ol class='cs-parts'>", pp.STOPPED + "<ol class='cs-parts'>", 1)
    assert _of_the_search(d.faults(page, asks)) == []
    assert _of_the_search(d.faults(page, wrong)) != []
    assert d.faults(page, text.replace(pp.STOPPED, "", 1)) - faults  # no forms and no word of why


@pytest.mark.parametrize("name", ["undecided", "some decided", "one event"])
def test_a_line_it_has_no_rule_for_is_a_mismatch(drawn, name):  # noqa: ANN001
    """The overseer's condition: a text of the search that no rule reads never passes unseen."""
    d = drawn(name)
    text = d.pages["claim_C05.html"]
    base = d.faults("claim_C05.html", text)
    places = (
        r"(<section class='agent' id='claim-search'><h2>.*?</h2>)",
        r"(<li id='claim-part-1'>)",
    )
    for tag in ("p", "li", "span", "strong"):
        for at in places:
            line = rf"\1<{tag}>The records agree on this.</{tag}>"
            new = re.sub(at, line, text, count=1, flags=re.S)
            assert new != text
            assert any("agree" in x[1] for x in d.faults("claim_C05.html", new) - base), (tag, at)


# the kinds a small case has a place for, by the state whose page has it
def _able(drawn) -> dict[str, tuple[Drawn, str]]:  # noqa: ANN001
    out: dict[str, tuple[Drawn, str]] = {}
    for name in ("some decided", "supported", "contradicted", "one event", "undecided"):
        d = drawn(name)
        for kind, plant in pp.PLANTERS.items():
            page = "report.html" if kind in pp.REPORT else "claim_C05.html"
            if kind not in out and plant(d.pages[page], random.Random(1)):  # noqa: S311
                out[kind] = d, page
    return out


def test_every_kind_of_planted_fault_is_caught(drawn):  # noqa: ANN001
    able = _able(drawn)
    assert len(able) >= len(pp.PLANTERS) - 2, set(pp.PLANTERS) - set(able)
    missed = []
    for kind, (d, page) in able.items():
        base = d.faults(page, d.pages[page])
        for seed in range(3):
            got = pp.PLANTERS[kind](d.pages[page], random.Random(seed))  # noqa: S311
            assert got is not None
            if not d.faults(page, got[0]) - base:
                missed.append((kind, got[1]))
    assert missed == []


# ---------------------------------------------------------------- the page and the log agree


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ("DELETE FROM messages WHERE id = :m", "found"),
        ("UPDATE messages SET body = 'need 3 more by friday' WHERE id = :m", "need 3 more"),
        ("UPDATE messages SET ts_utc = '2026-04-12T15:00:00Z' WHERE id = :m", "Apr 12, 2026"),
    ],
    ids=["its record is gone", "its words are others", "its time is another"],
)
def test_the_case_is_read_and_not_only_the_log(drawn, tmp_path, change, says):  # noqa: ANN001
    """A count, a quote and a record are held to the case's own rows: an answer whose log and page
    say the same of a record that is not so is a mismatch."""
    d = drawn("undecided")
    db = tmp_path / "changed.db"
    shutil.copy(d.db, db)
    with sqlite3.connect(db) as c:
        c.execute("PRAGMA foreign_keys = OFF")
        for (name,) in c.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        ).fetchall():
            c.execute(f'DROP TRIGGER "{name}"')
        assert c.execute(change, {"m": MSG}).rowcount == 1
    text = d.pages["claim_C05.html"]
    new = d.faults("claim_C05.html", text, db) - d.faults("claim_C05.html", text)
    on_card = [x for x in new if re.search(r"agent|table\.recs", x[0])]
    assert any(says in " ".join(x) for x in on_card), new


def test_a_search_in_words_names_a_filter_that_does_not_exist():
    said = in_words({"search": "messages", "filters": {"colour": "red"}, "ok": False})
    assert "a filter this search does not have, colour red" in said
    assert said.endswith("code could not run it")


def test_a_verdict_on_the_parts_is_the_one_its_reasons_give():
    shown = "Rule 5b: every part of the claim is shown by what it rests on, and was accepted"
    against = "Rule 5a: 'at \"6 p.m.\" that day' differs from msg:p:1 ({}).".format
    assert concluded([shown + " by an expert (expert-confirmed)."]) == "supported"
    assert concluded([against("accepted by an expert")]) == "contradicted"
    assert concluded([against("an expert's own finding")]) == "contradicted"
    assert concluded(["Rule 5b: every part of the claim was accepted as shown, but"]) == "unproven"
    assert concluded(["Rule 5c: 'x' differs from the records it cites."]) == "unproven"


def test_a_reason_is_read_with_the_claims_own_marks():
    """A stored reason writes a claim's words as Python does; a page that showed the backslash
    misquoted the document (found on a practice phone, 2026-12-31)."""
    claim = "He wrote \"76%, so not 'service.'\" at noon"
    part = "wrote \"76%, so not 'service.'\""
    stored = f"Rule 5c: {part!r}: an expert's word is missing."
    assert "\\'" in stored
    assert as_written(stored, claim) == f"Rule 5c: '{part}': an expert's word is missing."
    assert as_written(stored, "another claim") == stored


def test_parts_that_wait_count_as_needing_the_reviewer(drawn):  # noqa: ANN001
    for name, needs in (
        ("undecided", True),
        ("supported", False),
        ("decided since the verdict", True),
    ):
        counts = tc.Counts(drawn(name).db, ZONES)
        try:
            t = Totals(counts, re.compile("x^")).claims["C05"]
        finally:
            counts.close()
        assert bool(t.parts or t.parts_unread) is needs, name
        assert t.needs or not needs


def test_a_saved_contact_is_held_to_the_number_its_row_keeps_after_a_label() -> None:
    from eval.fidelity.trace_citations import Tracer

    class Kept:
        def texts(self) -> list[str]:
            return ["Dana", "O'Neil", "Mobile: (919) 555-0100\nHome: (919) 555-0111"]

    assert Tracer._contact("Dana O'Neil: (919) 555-0100", Kept())
    assert Tracer._contact("Dana O'Neil: (919) 555-0111", Kept())
    for wrong in ("Dana O'Neil: (919) 555-0101", "Dan O'Neil: (919) 555-0100", "Dana: 555-0100"):
        assert not Tracer._contact(wrong, Kept())


def test_a_phone_is_known_by_its_files_short_name(drawn) -> None:  # noqa: ANN001
    """A search may name the phone by its file ("ios17"): the wait for its zone was missed."""
    from eval.fidelity.read_search import phone_named

    r = tc.page_reader(drawn("undecided").db, ZONES)
    for i, phone in r.facts.phones.items():
        for name in (i, phone.source, phone.source.upper(), phone.label):
            assert phone_named(r, name) is phone
    assert phone_named(r, "another phone") is None

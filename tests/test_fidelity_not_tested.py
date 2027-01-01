"""Why a claim was not tested, as the citation tracer reads it (eval/fidelity/not_tested.py): the
sentence on the claim's page and in the report, and what it says of the case's calls and messages.

Synthetic case01, with one claim that says PETROV "said" words he typed on another day, and a
call of his on the day the claim gives (core/audit/told_or_typed.py). No model.
"""

from __future__ import annotations

import dataclasses
import json
import re
import zipfile
from collections import Counter
from pathlib import Path

import pytest

from core import pipeline
from core.audit import told_or_typed
from core.audit.assumption_filler import LocalAssumptionFiller
from core.audit.assumptions import TemplateAssumptionBuilder
from core.bundle import export
from core.bundle.verify import FAIL, verify_bundle
from core.contracts import ClaimStatus
from core.db import connect
from core.review.actions import set_claim_status
from eval import run_pipeline
from eval.fidelity import trace_citations as tc
from eval.fidelity.check_statements import Statements
from eval.fidelity.not_tested import MAYBE_SPOKEN, NOT_SET_UP, UNSETTLED, untrue
from eval.fidelity.read_words import PageReader
from eval.pipeline_fakes import fake_components
from tests.fake_model import FakeModel
from tests.test_affidavit_wording import W, proposal
from tests.test_fidelity_reader import HOST, ZONES
from ui.app import App, Request

QUOTE = "yeah he said. what do u have"
SPOKEN = f'On March 3, 2026, Daniel Petrov said, "{QUOTE}".'
STRANGER = SPOKEN.replace("Daniel Petrov", "Ivan Orlov")
TWICE = SPOKEN.replace(" said,", " wrote,").replace('".', '" twice.')
OURS = re.compile(r"not tested|no check|settles|Refused|record was searched", re.I)
Case = tuple[PageReader, dict[str, str], Path]


def _rows(text: str, name: str | None = None) -> str:
    name = name or ("Daniel Petrov" if text == SPOKEN else "Ivan Orlov")
    who = dict(people=[name], quoted_text=QUOTE)
    day = W("March 3, 2026", "2026-03-03T00:00", "2026-03-04T00:00")
    rows = [proposal("sender", **who), proposal("record_time", **who, window=day)]
    return json.dumps({"assumptions": [r.model_dump() for r in rows]})


def _made(db: Path, text: str, name: str | None = None) -> Case:
    conn = run_pipeline.build_case("case01", db)
    conn.execute("UPDATE claims SET text = ? WHERE id = 'C09'", (text,))
    for (cid,) in conn.execute("SELECT id FROM claims WHERE id != 'C09'").fetchall():
        set_claim_status(conn, cid, ClaimStatus.REMOVED, "expert:t")  # logged, as a bundle asks
    filler = LocalAssumptionFiller(
        FakeModel(_rows(text, name)), conn, template="{claim} {paragraph} {templates} {channels}"
    )
    parts = dataclasses.replace(
        fake_components(accept=False), assumptions=TemplateAssumptionBuilder(filler)
    )
    pipeline.run_audit(conn, parts, claim_ids=["C09"])
    conn.commit()
    conn.close()
    app = App(str(db), expert="Test Expert", port=8765)

    def get(path: str, **query: str) -> str:
        return app.handle(Request("GET", path, dict(query), dict(HOST))).text

    pages = {
        "home": get("/"),
        "claims": get("/claims"),
        "report": get("/report/read"),
        "claim": get("/claim", id="C09"),
    }
    r = tc.page_reader(db, ZONES)
    assert r is not None
    return r, pages, db


@pytest.fixture(scope="module")
def spoken(tmp_path_factory) -> Case:
    return _made(tmp_path_factory.mktemp("spoken") / "case01.db", SPOKEN)


@pytest.fixture(scope="module")
def stranger(tmp_path_factory) -> Case:
    return _made(tmp_path_factory.mktemp("stranger") / "case01.db", STRANGER)


@pytest.fixture(scope="module")
def twice(tmp_path_factory) -> Case:
    """The records were searched, and no check reads one of the claim's words."""
    return _made(tmp_path_factory.mktemp("twice") / "case01.db", TWICE, "Daniel Petrov")


OPENS = {"spoken": MAYBE_SPOKEN, "stranger": NOT_SET_UP, "twice": UNSETTLED}


def _logged(case: Case) -> str:
    return str(case[0].words.logged["C09"]["not_tested"])


def _faults(case: Case, kind: str, page: str) -> Counter:
    found = case[0].read(kind, f"{kind}.html", page, "C09" if kind == "claim" else None)
    return Counter((f.kind, f.shown, f.should) for f in found)


def _new(case: Case, kind: str, old: str, new: str) -> Counter:
    page = case[1][kind]
    assert old in page, old
    return _faults(case, kind, page.replace(old, new, 1)) - _faults(case, kind, page)


@pytest.mark.parametrize("which", [*OPENS])
def test_each_page_reads_clean(request, which):
    case = request.getfixturevalue(which)
    assert _logged(case).startswith(OPENS[which])
    for kind, page in case[1].items():
        left = [f for f in _faults(case, kind, page) if OURS.search(f[1] + f[2])]
        assert not left, (kind, left)
    assert OPENS[which][:60] in case[1]["claim"]
    assert not _untrue(case)


@pytest.mark.parametrize("which", [*OPENS])
@pytest.mark.parametrize(
    ("kind", "old", "new"),
    [
        ("claim", "Why it was not tested", "Why code could not set it up"),
        ("claim", "Refused: ", "Refused: not so; "),
        ("claims", "no check settles it", "no record was searched"),
        ("claims", "settles this claim. Check it", "settles this claim. Do not check it"),
        ("report", "When no check settles one", "When it could not set up a check"),
        ("report", "No check settles any part of this claim.", "Nothing was tested."),
    ],
)
def test_other_words_are_a_fault(request, which, kind, old, new):
    assert _new(request.getfixturevalue(which), kind, old, new)


@pytest.mark.parametrize("kind", ["claim", "report"])
def test_a_page_that_opens_with_the_other_sentence_is_a_fault(spoken, stranger, twice, kind):
    assert _new(twice, kind, UNSETTLED, NOT_SET_UP)
    assert _new(spoken, kind, MAYBE_SPOKEN, NOT_SET_UP)
    assert _new(stranger, kind, NOT_SET_UP, MAYBE_SPOKEN)
    assert _new(spoken, kind, MAYBE_SPOKEN, "")


def _untrue(case: Case) -> list[str]:
    s = Statements(case[2])
    s.run()
    s.close()
    assert s.read["why a claim was not tested"] == 1
    return [what for where, what in s.bad if where == "C09 not tested"]


@pytest.mark.parametrize(
    ("old", "new", "what"),
    [
        (MAYBE_SPOKEN, NOT_SET_UP, "do not say the same"),
        (MAYBE_SPOKEN, "Not tested: not now.", "does not know"),
        ("that was, or may have been, in that time", "in that time", "a form"),
        ("(call:", "(call:x", "is no call"),
        ("(msg:", "(msg:x", "is no message"),
        ("(msg:", "(call:item1:Call Log!7, msg:", "is no message"),
        ("Refused: ", "Refused: no person; ", "do not say the same"),
    ],
)
def test_a_reason_that_is_not_so_is_found(spoken, old, new, what):
    logged = _logged(spoken)
    assert old in logged
    c = connect(spoken[2])
    assert not untrue(c, SPOKEN, logged)
    assert any(what in x for x in untrue(c, SPOKEN, logged.replace(old, new, 1)))
    c.close()


def test_a_claim_edited_since_is_held_to_the_words_it_was_audited_with(spoken, tmp_path):
    db = tmp_path / "edited.db"
    db.write_bytes(spoken[2].read_bytes())
    conn = connect(db)
    text = SPOKEN.replace(QUOTE, "bring the van round")
    set_claim_status(conn, "C09", ClaimStatus.EDITED, "expert:t", text=text)
    conn.commit()
    conn.close()
    assert not _untrue((spoken[0], spoken[1], db))


def test_the_messages_named_hold_the_words_the_claim_quotes(spoken):
    c = connect(spoken[2])
    other = SPOKEN.replace(QUOTE, "bring the van round")
    assert any("holds none of the words" in x for x in untrue(c, other, _logged(spoken)))
    for open_, close in ("‘’", "''", "“”"):  # the filler reads single marks as a quote too
        assert not untrue(c, SPOKEN.replace(f'"{QUOTE}"', open_ + QUOTE + close), _logged(spoken))
    second = f"{NOT_SET_UP} Refused: no person; {_logged(spoken).partition('Refused: ')[2]}"
    assert untrue(c, SPOKEN, second) == ["the reason that a call may hold the words is not first"]
    c.close()


def test_the_bundle_holds_the_call_and_the_message_the_reason_names(spoken, tmp_path):
    conn = connect(spoken[2])
    out = tmp_path / "bundle.zip"
    export.export_bundle(conn, out, "expert:Test Expert", counsel_confirmed=True)
    assert not [f for f in verify_bundle(out) if f.level == FAIL]
    with zipfile.ZipFile(out) as z:
        for table in ("calls", "messages"):
            rows = z.read(next(n for n in z.namelist() if n.endswith(f"tables/{table}.jsonl")))
            ids = [json.loads(line)["id"] for line in rows.decode().splitlines()]
            assert ids and all(i in _logged(spoken) for i in ids)
    conn.close()


def test_a_record_named_only_in_a_refused_answer_stays_out_of_the_bundle(tmp_path):
    """The refusal repeats the name the model gave, here the words of the call reason with a
    message's id: only the records the check itself named ship (Grok on #399)."""
    mid = "msg:item1:Chats!940"
    name = f"{told_or_typed.SPOKEN} ({mid})"
    r, _pages, db = _made(tmp_path / "case01.db", SPOKEN, name)
    logged = str(r.words.logged["C09"]["not_tested"])
    assert logged.startswith(NOT_SET_UP) and name in logged
    conn = connect(db)
    p = export.plan(conn, pipeline.view_run(conn), ())
    row = conn.execute("SELECT rowid FROM messages WHERE id = ?", (mid,)).fetchone()[0]
    assert row not in p.keep["messages"]
    conn.close()


def test_an_audit_stored_without_the_named_records_exports_without_them(tmp_path, monkeypatch):
    append = pipeline.audit_log.append

    def older(conn, when, actor, action, payload, *a, **k):  # noqa: ANN001, ANN002, ANN003, ANN202
        payload = {k: v for k, v in payload.items() if k != "not_tested_records"}
        return append(conn, when, actor, action, payload, *a, **k)

    monkeypatch.setattr(pipeline.audit_log, "append", older)
    case = _made(tmp_path / "case01.db", SPOKEN)
    monkeypatch.undo()
    conn = connect(case[2])
    assert _logged(case).startswith(MAYBE_SPOKEN)
    assert "not_tested_records" not in pipeline.view_run(conn)
    out = tmp_path / "bundle.zip"
    export.export_bundle(conn, out, "expert:Test Expert", counsel_confirmed=True)
    assert not [f for f in verify_bundle(out) if f.level == FAIL]
    with zipfile.ZipFile(out) as z:
        for table in ("calls", "messages"):
            assert not z.read(next(n for n in z.namelist() if n.endswith(f"tables/{table}.jsonl")))
    conn.close()


_END = "; the claim stays unproven."
_AT = "code could not read the claim's own words: not tested, because the claim "
_CALLS = {"call:p:Log!1": 1860, "call:p:Log!2": 1859, "call:p:Log!3": 2251, "call:p:Log!4": 4500}


def _says(claim: str, why: str) -> list[str]:
    c = connect(":memory:")
    c.execute("CREATE TABLE calls (id TEXT, app TEXT, duration_s INTEGER)")
    c.executemany("INSERT INTO calls VALUES (?, 'WhatsApp', ?)", _CALLS.items())
    lead = UNSETTLED if "not tested, because " in why else NOT_SET_UP
    return untrue(c, claim, f"{lead} Refused: {why}{_END}")


def _longer(said: str, calls: str) -> str:
    return (
        f'{_AT}gives a length of "{said}", and a call up to a quarter longer may be what it means:'
        f" {calls}"
    )


@pytest.mark.parametrize(
    ("said", "calls", "what"),
    [
        ("half an hour", "call:p:Log!1 (1860 s)", None),
        ("an hour", "call:p:Log!4 (4500 s)", None),
        ("half an hour", "call:p:Log!1 (1861 s)", "is no call of 1861 s"),
        ("half an hour", "call:p:Log!9 (1860 s)", "is no call of 1860 s"),
        ("half an hour", "call:p:Log!2 (1859 s)", "is not longer than"),
        ("half an hour", "call:p:Log!1 (1860 s), call:p:Log!3 (2251 s)", "is not longer than"),
        ("two hours", "call:p:Log!4 (4500 s)", "is no word of the claim's own"),
        ("half an hour", "a call", "a form the tracer does not know"),
    ],
)
def test_a_longer_call_a_reason_names_is_one(said, calls, what):
    claim = f"They had a call of {'half an hour' if said != 'an hour' else said}."
    bad = _says(claim, _longer(said, calls))
    assert (not bad) if what is None else any(what in x for x in bad), bad


@pytest.mark.parametrize(
    ("claim", "app", "what"),
    [
        ("Petrov and Orlov spoke on March 3.", "", None),
        ("Petrov and Orlov spoke on March 3.", "WhatsApp ", None),
        ("Petrov and Orlov spoke on March 3.", "Signal ", "no call of this case was on Signal"),
        ("Petrov called Orlov on March 3.", "", "does not say that two people spoke"),
    ],
)
def test_a_call_nobody_answered(claim, app, what):
    why = (
        f"{_AT}says the two spoke on a call, and code finds no answered {app}call in that time that"
        " it can tie to both of them"
    )
    bad = _says(claim, why)
    assert (not bad) if what is None else any(what in x for x in bad), bad


def test_a_length_code_does_not_read_is_the_claims():
    why = "code does not read how long '{}' may be"
    assert not _says("The call took half a minute.", why.format("half a minute"))
    assert _says("The call took a minute.", why.format("half a minute"))


@pytest.mark.parametrize(
    ("claim", "why", "what"),
    [
        ("He called on December 31, 9999.", "the year 9999; not read", None),
        ("He called on January 1, 0001.", "the year 0001; not read", None),
        ("He called on December 31, 9999.", "the year 9998; not read", "no year of the claim's"),
        ("He called on December 31, 2022.", "the year 2022; not read", "that can be read"),
        ('He wrote "in 9999" on March 3.', "the year 9999; not read", "no year of the claim's"),
        ("He called on December 31, 9999.", "the year 9999 is not read", "in a form"),
    ],
)
def test_a_year_that_is_not_read_is_the_claims(claim, why, what):
    bad = _says(claim, why)
    assert (not bad) if what is None else any(what in x for x in bad), bad

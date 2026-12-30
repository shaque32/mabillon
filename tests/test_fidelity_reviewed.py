"""A case an examiner has reviewed, read whole by the citation tracer: records accepted, dismissed
and opened again, near misses answered, the verdicts run again, some confirmed and some overridden.

The case is the synthetic case01, its labels the scripted ones, the reviewer made up. Each planted
fault changes one thing on a page, and names what kind of fault it is.
"""

from __future__ import annotations

import re
import subprocess
import sys
import urllib.parse
from collections import Counter
from html import unescape
from pathlib import Path

import pytest

from core import pipeline
from core.audit import near_miss
from core.contracts import (
    Assumption,
    EvidenceCandidate,
    EvidenceStatus,
    StanceLabel,
    Verdict,
)
from core.db import connect
from core.review import actions
from core.review.redecide import redecide
from eval import demo, run_pipeline
from eval.fidelity import trace_citations as tc
from eval.fidelity.read_words import PageReader
from eval.pipeline_fakes import FAKE_STANCE_RUN
from ui.app import App, Request

ME = "expert:Test Expert"
ZONES = {"item1": "America/New_York", "item2": "America/New_York"}
HOST = {"host": "127.0.0.1:8765"}
YES, NO, OPEN = EvidenceStatus.ACCEPTED, EvidenceStatus.DISMISSED, EvidenceStatus.OPEN
WHY = {YES: "The record says so.", NO: "It is about another matter.", OPEN: "Read it again."}
# what the examiner does with every tenth record, one after the other; nothing with the last
TURNS = [(YES,), (NO,), (YES,), (YES, OPEN), (YES,), (NO, OPEN, YES), (YES,), (YES,), (NO,), ()]

EVERY = 9  # of the many record pages, one in so many is read


def review(db: Path) -> None:
    """The review itself, through the product's own actions."""
    c = connect(db)
    rows = c.execute("SELECT id FROM evidence_items WHERE stance != 'irrelevant' ORDER BY id")
    for k, (i,) in enumerate(rows.fetchall()):
        for how in TURNS[k % len(TURNS)]:
            actions.decide_evidence(c, i, how, ME, WHY[how])
    run = pipeline.view_run(c)
    answered = 0
    for claim, had in run["manifest"].items():
        checks = pipeline.load_checks(c, had["checks"])
        parts = pipeline.load_assumptions(c, had["assumptions"])
        for group in near_miss.groups(near_miss.shown(c, claim, parts, checks)):
            answered += 1
            seen = near_miss.group_seen(group)
            yes = answered % 2 == 1
            actions.answer_near_miss(c, claim, group[0].check.id, yes, ME, "Read it.", seen=seen)
    redecide(c, ME)
    c.commit()
    last = "(SELECT id FROM pipeline_runs ORDER BY started_at_utc DESC, rowid DESC LIMIT 1)"
    sql = f"SELECT claim_id, verdict FROM verdicts WHERE pipeline_run_id = {last} ORDER BY 1"  # noqa: S608
    by: dict[str, list[str]] = {}
    for claim, verdict in c.execute(sql).fetchall():
        by.setdefault(verdict, []).append(claim)
    print({k: len(v) for k, v in by.items()}, answered)
    for claims in by.values():
        actions.confirm_verdict(c, claims[0], ME, "Agreed.")
    said = "The export may be cut."
    actions.override_verdict(c, by["contradicted"][-1], Verdict.UNPROVEN, ME, said)
    actions.override_verdict(c, by["unproven"][-1], Verdict.CONTRADICTED, ME, "Another number.")
    c.commit()
    c.close()


class Labels(demo.ScriptedLabeler):
    """The scripted labels under a name of their own, so no page says it is the demo."""

    model_runs = (
        FAKE_STANCE_RUN.model_copy(
            update={"id": "mr:t", "model_name": "test-labeler", "params": {}}
        ),
    )

    def label(self, assumption: Assumption, candidate: EvidenceCandidate) -> StanceLabel:
        said = super().label(assumption, candidate)
        return said.model_copy(update={"model_run_id": self.model_runs[0].id})


@pytest.fixture(scope="module")
def case(tmp_path_factory) -> tuple[PageReader, dict[str, str]]:
    """The reviewed case's pages, and the reader of them."""
    db = tmp_path_factory.mktemp("reviewed") / "case01.db"
    run_pipeline.build_case("case01", db).close()
    c = connect(db)
    # the real checks and the signed sheet's assumptions, with scripted labels and no AI reviewer
    made = Labels(c, demo.load_gold())
    parts = pipeline.real_components(
        c,
        replace={"labeler": made, "reviewer": None},
        filler=run_pipeline.spec_filler(demo.SHEET, c),
    )
    pipeline.run_audit(c, parts)
    c.commit()
    c.close()
    review(db)
    app = App(str(db), expert="Test Expert", port=8765)

    def get(path: str, **query: str) -> str:
        return app.handle(Request("GET", path, query, dict(HOST))).text

    paths = {"home": "/", "claims": "/claims", "front": "/report", "report": "/report/read"}
    pages = {f"{name}.html": get(path) for name, path in paths.items()}
    c = connect(db)
    claims = c.execute("SELECT id FROM claims WHERE status != 'removed' ORDER BY id").fetchall()
    c.close()
    for (i,) in claims:
        pages[f"claim_{i}.html"] = get("/claim", id=i)
    held = "".join(page for name, page in pages.items() if name.startswith("claim_"))
    linked = sorted({*re.findall(r"href='/evidence\?id=([^'#]+)", held)})
    for k, i in enumerate(linked[::EVERY]):
        pages[f"evidence_{k:03}.html"] = get("/evidence", id=urllib.parse.unquote(unescape(i)))
    r = tc.page_reader(db, ZONES)
    assert r is not None
    return r, pages


def _faults(r: PageReader, name: str, page: str) -> Counter:
    kind, _, claim = name.removesuffix(".html").partition("_")
    found = r.read(kind, name, page, claim if kind == "claim" else None)
    return Counter((f.kind, f.shown, f.should) for f in found)


# words of the made-up case that no reviewed page adds: its Excel exports, its local model, a build
# with changes not committed, a claim two of whose parts one record supports, counted twice
OTHERWISE = re.compile(
    r"sheet|Chats!|Excel|Row in the file|local model|uncommitted|account name for|saved contact for"
    r"|The (?:last before|first after) between|Searched|\{times\}|\{untagged\}|examiner tagged"
    r"|no larger source|records? it reads as support"
)


def test_a_reviewed_case_is_read_whole(case):
    r, pages = case
    kinds = Counter(name.partition("_")[0].removesuffix(".html") for name in pages)
    assert kinds["claim"] == 20 and kinds["evidence"] > 40 and len(kinds) == 6
    for name, page in pages.items():
        left = [f for f in _faults(r, name, page) if not OTHERWISE.search(f[1] + f[2])]
        assert left == [], name


# what is wrong; the pages it is planted on; the words changed, and what they are changed to
PLANTED = [
    ("who decided", "claim", r"(Accepted by an expert: )Test Expert", r"\1Best Expert"),
    ("who decided", "evidence", r"(rc-by'>)Test Expert", r"\1Best Expert"),
    ("who decided", "report", r"(Accepted by expert:)Test Expert", r"\1Best Expert"),
    ("the decision", "claim", r"confirmed: accepted by an expert", "dismissed by an expert"),
    ("the decision", "evidence", r"Accepted: it does", "Dismissed: it does not"),
    ("the decision", "evidence", r"Dismissed: it does not", "Accepted: it does"),
    ("the reason", "claim", r"The record says so\.", "The record says otherwise."),
    ("the reason", "evidence", r"The record says so\.", "The record says otherwise."),
    ("the reason", "report", r"The record says so\.", "The record says otherwise."),
    ("when", "evidence", r"(\d\d:\d\d:)\d\d UTC(?=<)", r"\g<1>61 UTC"),
    ("an earlier decision left out", "evidence", r"<ol class='rc-past'>.*?</ol>", ""),
    ("an earlier decision left out", "evidence", r"Before that:", ""),
    ("the verdict beside it", "evidence", r"(is now <span.*?</svg>)[A-Z]\w+", r"\1Disproved"),
    ("an open item called decided", "claim", r">Reopened<", ">Accepted by an expert<"),
    ("an open item called new", "claim", r">Reopened<", ">Not reviewed<"),
    ("how many are decided", "claim", r">(\d+) decided<", ">77 decided<"),
    ("how many wait", "claim", r">(\d+) to review<", ">77 to review<"),
    ("how many wait", "claims", r"\d+ claims need you", "77 claims need you"),
    ("how many wait", "front", r"\d+( of 20 claims left)", r"77\1"),
    ("how many decisions", "front", r"\d+ decisions on records", "777 decisions on records"),
    ("how many confirmed", "home", r"\d+( of 20 confirmed)", r"19\1"),
    ("the count of a verdict", "report", r"(Contradicted</td><td[^>]*>)\d+", r"\g<1>17"),
    ("the state of a part", "claim", r"Records found \(confirmed\)", "Not established"),
    ("the state of a part", "claim", r"Not established(?=</span>)", "Records found (confirmed)"),
    ("whose verdict", "claim", r"(Verdict overridden by )Test Expert", r"\1Best Expert"),
    ("whose verdict", "report", r"(Verdict confirmed by )Test Expert", r"\1Best Expert"),
    ("what became of it", "claim", r"Verdict overridden by", "Verdict confirmed by"),
    ("the note on a verdict", "claim", r"The export may be cut\.", "The export is whole."),
    ("an override not said", "claim", r"Unproven \(expert override\)", "Unproven"),
    ("an override not said", "report", r"Contradicted \(expert override\)", "Contradicted"),
    ("a count set aside", "claim", r"An expert dismissed \d+ rec", "An expert dismissed 9 rec"),
    ("a count set aside", "claim", r"\d+ are left, and the claim", "12 are left, and the claim"),
    ("a count set aside", "report", r"\d+ are left, and the claim", "12 are left, and the claim"),
    ("an accepted record", "claim", r"An expert accepted (?:each|it)\.", "Nobody reviewed it."),
    ("a form for another record", "claim", r"(name='id' value='ev:asm:C\d)(\d)", r"\g<1>X"),
    ("the run it rests on", "report", r"(from run:\d+T)\d{6}", r"\g<1>000000"),
    ("a decision the case lacks", "evidence", r"(<ol class='rc-past'>)", r"\1<li>Accepted</li>"),
]


@pytest.mark.parametrize(("what", "where", "old", "new"), PLANTED)
def test_a_fault_in_a_review_is_named(case, what, where, old, new) -> None:
    r, pages = case
    planted = 0
    for name, page in pages.items():
        if name.removesuffix(".html").partition("_")[0] != where or planted == 3:
            continue
        changed = re.sub(old, new, page, count=1, flags=re.DOTALL)
        if changed == page:
            continue
        planted += 1
        assert _faults(r, name, changed) - _faults(r, name, page), f"{what} on {name}"
    assert planted, f"no page to plant on: {what}"


@pytest.mark.parametrize("first", ["read_claim_words", "page_floor", "read_people", "read_case"])
def test_the_module_imported_first_changes_no_rule(first) -> None:
    """The first rule that fits reads a part, so an import elsewhere must not reorder them."""
    show = (
        "from eval.fidelity import {}, read_words as w\n"
        "try: w.PageReader(None, None)\n"
        "except AttributeError: pass\n"
        "for k, v in sorted(w.RULES.items()):\n"
        "    print(k, [(f.__module__, f.__name__) for _, f in v])"
    )
    said = [
        subprocess.run(  # noqa: S603 - this test's own words
            [sys.executable, "-c", show.format(m)], capture_output=True, text=True, check=True
        ).stdout
        for m in ("trace_citations", first)
    ]
    assert said[0] == said[1] and "read_claim" in said[0]

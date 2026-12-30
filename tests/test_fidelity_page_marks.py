"""Page faults the citation tracer once passed (the recheck of 2026-12-30): a true-looking sentence
on the wrong claim, words hidden, struck out or recoloured, a button or a link about something
else, and a version read off the page itself. Each is planted in a page drawn by the app."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from core import pipeline
from core.casework import cloud
from core.db import connect
from core.report.html import REPORT_VERSION
from eval import run_pipeline
from eval.fidelity import trace_citations as tc
from eval.pipeline_fakes import fake_components
from ui.app import App, Request

ZONES = {"item1": "America/New_York", "item2": "America/New_York"}
ME = "expert:Dana Reyes"
HERE = "<span class='pill' title='Every model step runs on this computer'>On this computer</span>"
FAST = (
    "<a class='pill' href='/setup?open=model#cloud' title='One question at a time goes to"
    " Anthropic'>Fast: Opus</a>"
)
USED = (
    "<span class='pill' title='Questions from this case were sent to Anthropic.'>"
    "Cloud AI used</span>"
)


def _drawn(db: Path) -> dict[str, str]:
    app = App(str(db), expert="Dana Reyes", port=8765, model_check=None)
    ids = [x for (x,) in connect(db).execute("SELECT id FROM claims ORDER BY id")]
    at = {"home": "/", "report": "/report/read", "front": "/report"}
    at |= {x: f"/{x}" for x in ("claims", "gaps", "identities", "selection", "timeline")}
    host = {"host": "127.0.0.1:8765"}
    out = {k: app.handle(Request("GET", p, {}, host)).text for k, p in at.items()}
    return out | {i: app.handle(Request("GET", "/claim", {"id": i}, host)).text for i in ids}


@pytest.fixture(scope="module")
def case(tmp_path_factory):
    db = tmp_path_factory.mktemp("marks") / "case01.db"
    run_pipeline.build_case("case01", db).close()
    c = connect(db)
    pipeline.run_audit(c, fake_components(accept=False))
    c.commit()
    c.close()
    return tc.page_reader(db, ZONES), _drawn(db), db


def _faults(r, name: str, page: str) -> list[tuple[str, str, str]]:
    claim = name if name in r.words.claims else None
    found = r.read("claim" if claim else name, f"{name}.html", page, claim)
    return [(f.kind, f.shown, f.should) for f in found]


def _new(case, name: str, page: str) -> list[tuple[str, str, str]]:
    """What the tracer says of the changed page and not of the page as it was."""
    r, pages, _ = case
    assert page != pages[name], "nothing was planted"
    before = _faults(r, name, pages[name])
    return [f for f in _faults(r, name, page) if f not in before]


CLAIM, OTHER = "C01", "C02"  # both tested, and unproven


def test_the_pages_as_drawn_hold_none_of_these_faults(case) -> None:
    r, pages, _ = case
    ours = ("nothing here", "words nothing on the page changes", "words that everybody sees")
    for name, page in pages.items():
        said = _faults(r, name, page)
        assert not [f for f in said if f[2] in ours or "a link to" in f[2] or "a form" in f[2]]
        assert not [f for f in said if "style sheet" in f[2] or "in the colour of" in f[1]]


@pytest.mark.parametrize(
    "untrue",
    [
        "Not tested: Mabillon could not set up what to check for this claim, so no record was"
        " searched and the claim stays unproven.",
        "A check on the phone records failed. A failed check on its own contradicts the claim.",
        "Why it was not tested",
        "No evidence item to decide.",
        "No relevant evidence items.",
        "Records the failed check cites",
        "Sources in this case",
        "Verdict",
        "Flag a record Mabillon missed",
        "Limit: untested export format",
    ],
)
def test_a_known_sentence_on_the_wrong_claim_is_a_fault(case, untrue: str) -> None:
    name = CLAIM
    page = case[1][name]
    at = page.index("<section class='vcard")
    assert _new(case, name, f"{page[:at]}<p>{untrue}</p>{page[at:]}")


def test_a_button_said_twice_is_a_fault(case) -> None:
    name = CLAIM
    page = case[1][name]
    button = "<button type='submit'>Confirm this verdict</button>"
    assert _new(case, name, page.replace(button, button * 2, 1))


HIDE = ("<span style='display:none'>", "</span>"), ("<span hidden>", "</span>"), ("<s>", "</s>")


@pytest.mark.parametrize(("start", "end"), [*HIDE, ("<span class='vh'>", "</span>")])
def test_words_nobody_sees_are_a_fault(case, start: str, end: str) -> None:
    name = CLAIM
    page = re.sub(
        r"(<span class='verdict v-unp'>)([^<]+)(</span>)",
        rf"\g<1>{start}\g<2>{end}\g<3>",
        case[1][name],
        count=1,
    )
    assert _new(case, name, page)


@pytest.mark.parametrize(
    "css",
    [
        ".verdict::after { content: 'Contradicted'; }",
        '.verdict::after { content: "\\4e\\4f"; }',
        ".gap { display: none; }",
    ],
)
def test_a_style_sheet_that_speaks_or_hides_is_a_fault(case, css: str) -> None:
    name = CLAIM
    _faults(case[0], "home", case[1]["home"])  # the style sheet of the app's pages, as it is
    page = case[1][name]
    assert _new(case, name, page.replace("</style>", f"{css}</style>", 1))
    assert _new(case, name, page.replace("</head>", f"<style>{css}</style></head>", 1))


def test_a_verdict_in_another_ones_colour_is_a_fault(case) -> None:
    for where in (CLAIM, "claims"):
        page = case[1][where]
        assert _new(case, where, re.sub(r"(verdict|s-unp) v-unp", r"\1 v-sup", page, count=1))


def test_a_form_about_another_claim_is_a_fault(case) -> None:
    name, other = CLAIM, OTHER
    page = case[1][name]
    field = "<input type='hidden' name='claim' value='{}'>"
    assert _new(case, name, page.replace(field.format(name), field.format(other), 1))


def test_an_answer_chosen_for_the_person_is_a_fault(case) -> None:
    name = CLAIM
    page = case[1][name].replace("value='supported' required>", "value='supported' checked>", 1)
    assert _new(case, name, page)


@pytest.mark.parametrize(
    ("was", "put"),
    [
        ("href='/claims'", "href='/gaps'"),
        ("href='/report'", "href='https://example.org/'"),
        ("href='/log'", "href='#nowhere'"),
    ],
)
def test_a_link_that_goes_elsewhere_is_a_fault(case, was: str, put: str) -> None:
    assert _new(case, "home", case[1]["home"].replace(was, put))


def test_a_paragraphs_link_opens_that_paragraph(case) -> None:
    page = case[1]["report"]
    to = re.findall(r"href='#(st:para:[^']+)'>page", page)
    other = next(x for x in to if x != to[0])
    assert _new(case, "report", page.replace(f"href='#{to[0]}'>page", f"href='#{other}'>page", 1))


def test_a_report_names_the_version_that_wrote_it(case) -> None:
    page = case[1]["report"]
    assert _new(case, "report", page.replace(REPORT_VERSION, "0.9.9"))
    page = re.sub(r"(Other explanations \(code\)</td><td[^>]*>)[\d.]+", r"\g<1>9.9.9", page)
    assert _new(case, "report", page)


# ---- where the case's model runs


def test_a_case_that_asked_the_cloud_never_says_every_step_ran_here(case, tmp_path) -> None:
    import shutil

    r, pages, db = case
    assert not _new(case, "home", pages["home"] + " ")
    # a case that asked the cloud nothing never says that it did
    assert _new(case, "home", pages["home"].replace(HERE, FAST))
    assert _new(case, "home", pages["home"].replace(HERE, USED))

    sent = tmp_path / "case01.db"
    shutil.copy(db, sent)
    c = connect(sent)
    cloud.set_cloud(c, ME, allowed=True, csam=False)
    c.execute("UPDATE model_runs SET model_sha256 = 'api:' || model_sha256")
    c.commit()
    c.close()
    home = _drawn(sent)["home"]
    asked = tc.page_reader(sent, ZONES)
    pill = r"<(a|span) class='pill'.*?</\1>"

    def wrong(shown: str) -> bool:
        said = _faults(asked, "home", re.sub(pill, shown, home, count=1))
        return any("where it should be" in f[2] for f in said)

    assert wrong(HERE)
    assert not wrong(FAST)
    assert not wrong(USED)

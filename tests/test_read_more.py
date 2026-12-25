"""The demo text trim (2026-12-09): a long explanation shows as one short line with the full
wording in a native "Read more" fold on the same page. Nothing is cut: each test holds the
full text to the fold, so a later trim cannot drop it."""

from __future__ import annotations

import html
import re

import pytest

from core.casework import cases
from core.casework import cloud as cloud_policy
from eval import demo
from ui import pages, setup_page
from ui.app import App, Request

PORT = 8766
HOST = {"host": f"127.0.0.1:{PORT}"}
FOLD = re.compile(
    r"<details class='readmore'(?: open)?><summary>(.*?)</summary>(.*?)</details>", re.S
)


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> App:
    root = tmp_path_factory.mktemp("demo")
    demo.reset(root)
    (case,) = cases.list_cases(demo.cases_dir(root))
    a = App(home=demo.cases_dir(root), port=PORT, model_check=None)
    a.open_case(case)
    return a


def get(app: App, path: str, **query: str) -> str:
    return app.handle(Request("GET", path, query, dict(HOST))).body.decode()


def folds(page: str) -> list[str]:
    """The text inside each Read more fold of a page, unescaped."""
    return [html.unescape(body) for _, body in FOLD.findall(page)]


def visible(page: str) -> str:
    """The page without what its folds hold: what shows before anything is opened."""
    return html.unescape(re.sub(r"<details\b.*?</details>", "", page, flags=re.S))


def test_read_more_is_a_native_fold_with_the_whole_text_inside():
    out = pages.read_more("One line.", "<p>The whole text.</p>")
    assert out == (
        "<p class='short'>One line.</p>"
        "<details class='readmore'><summary>Read more</summary><p>The whole text.</p></details>"
    )
    assert "<script" not in out
    assert pages.read_more("", "<p>x</p>").startswith("<details class='readmore'>")


def test_a_fold_says_what_it_holds_to_a_screen_reader(app):
    out = pages.read_more("One line.", "<p>x</p>", "about the backup")
    assert "<summary>Read more<span class='vh'>: about the backup</span></summary>" in out
    for path in ("/setup", "/selection", "/log"):  # no two folds of a page read the same
        heads = [head for head, _ in FOLD.findall(get(app, path))]
        assert heads and all("<span class='vh'>" in h for h in heads), path
        assert len(set(heads)) == len(heads), path


def test_the_short_fast_line_is_the_signed_text_word_for_word():
    for sentence in setup_page.FAST_SHORT:
        assert sentence in cloud_policy.FAST_EXPLAINED


def test_set_up_shows_one_sentence_of_the_fast_explanation_and_folds_all_of_it(app):
    page = get(app, "/setup")
    # the choice, from its headline to its Save button (the cards hold forms of their own)
    cloud = page.split("<div id='cloud'>", 1)[1].split("Save the choice</button>", 1)[0]
    assert cloud_policy.FAST_EXPLAINED in folds(cloud)[0]  # every signed word, on the page
    shown = visible(cloud)
    assert "With Fast, Mabillon sends one question at a time to Anthropic." in shown
    # "never leave this computer" does not show without the list of what is sent beside it
    assert "never leave this computer" not in shown
    assert "kept up to 2 years" not in shown  # the detail waits in the fold
    # the expert's own statement, which says excerpts of the evidence are sent, and the
    # stay-local box are never folded
    assert cloud_policy.ATTESTATION in shown and cloud_policy.CSAM_NOTE in shown
    assert "excerpts of its evidence to be sent" in shown


def test_folds_are_drawn_open_on_a_page_that_reloads_itself(app, monkeypatch):
    """Set up reloads every 10 s while a job runs; a fold the expert opened would snap shut on
    each reload, so while it reloads the folds are open and the long text shows."""
    still = get(app, "/setup")
    assert "<details class='readmore'>" in still and "http-equiv='refresh'" not in still
    real = setup_page.setup_page

    def while_a_job_runs(conn, page, **kw):  # the same page, as drawn during a model check
        return real(conn, page, **{**kw, "job_kind": "model_check"})

    monkeypatch.setattr(setup_page, "setup_page", while_a_job_runs)
    busy = get(app, "/setup")
    assert "http-equiv='refresh'" in busy
    assert "<details class='readmore'>" not in busy
    assert busy.count("<details class='readmore' open>") == still.count(
        "<details class='readmore'>"
    )
    # the open text is not said twice: a short line the fold repeats is left out
    first = html.escape(setup_page.FAST_SHORT[0])
    assert still.count(first) == 2 and busy.count(first) == 1


def test_an_open_fold_drops_the_short_line_it_repeats_and_keeps_one_that_adds():
    same = pages.read_more("One line.", "<p>One line. And the rest.</p>")
    assert pages._FOLD.sub(pages._drawn_open, same) == (
        "<details class='readmore' open><summary>Read more</summary>"
        "<p>One line. And the rest.</p></details>"
    )
    colon = pages.read_more("Makes a copy.", "<p>Makes a copy: all of it.</p>")
    assert "<p class='short'>" not in pages._FOLD.sub(pages._drawn_open, colon)
    adds = pages.read_more("About 6 h, not measured here.", "<p>About 6 h (25 calls).</p>")
    assert pages._FOLD.sub(pages._drawn_open, adds).startswith(
        "<p class='short'>About 6 h, not measured here.</p><details class='readmore' open>"
    )
    bare = pages.read_more("", "<p>x</p>")
    assert pages._FOLD.sub(pages._drawn_open, bare).startswith("<details class='readmore' open>")

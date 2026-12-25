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
from ui import pages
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
    host = {"host": f"127.0.0.1:{app.port}"}
    return app.handle(Request("GET", path, query, host)).body.decode()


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
    # no two folds of a page read the same
    heads = [head for head, _ in FOLD.findall(get(app, "/timeline"))]
    assert heads and all("<span class='vh'>" in h for h in heads)
    assert len(set(heads)) == len(heads)
    # Quoted messages folds no explanation: its folds are lists, each named for what it holds
    page = get(app, "/selection").split("<div class='pl pg-selection'>", 1)[1]
    heads = re.findall(r"<summary>(.*?)</summary>", page)
    assert heads == ["5 quotes not looked up", "For the record"]
    # the Audit log's folds are its rows and their entries: each names what it holds
    log = get(app, "/log").split("<div class='pg-log'>", 1)[1]
    heads = re.findall(r"<summary>(.*?)</summary>", log)
    assert len(heads) > 20 and len(set(heads)) == len(heads)


def test_set_up_shows_the_whole_cloud_explanation_word_for_word_in_view(app):
    """The signed text is not cut and not folded: each part stands under what it answers, and
    the parts read one after the other are the text."""
    page = get(app, "/setup", open="model")
    # the choice, from its first question to its Save button
    cloud = page.split("id='cloud'", 1)[1].split("Save and go to step 5</button>", 1)[0]
    shown = visible(cloud)
    means = shown.split("What the cloud means for this case", 1)[1].split("</dl>", 1)[0]
    parts = re.findall(r"<dt>(.*?)</dt><dd>(.*?)</dd>", means, re.S)
    assert " ".join(said for _, said in parts) == cloud_policy.FAST_EXPLAINED
    named = {name: said for name, said in parts}
    assert named["What is sent"].startswith("With Fast, Mabillon sends one question at a time")
    assert "never leave this computer" in named["What stays here"]
    assert "kept up to 2 years" in named["What Anthropic keeps"]
    # the expert's own statement, which says excerpts of the evidence are sent, and the
    # stay-local box are never folded either
    assert cloud_policy.ATTESTATION in shown and cloud_policy.CSAM_NOTE in shown
    assert "excerpts of its evidence to be sent" in shown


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

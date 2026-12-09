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
FOLD = re.compile(r"<details class='readmore'><summary>([^<]*)</summary>(.*?)</details>", re.S)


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


def test_the_short_fast_line_is_the_signed_text_word_for_word():
    for sentence in pages.FAST_SHORT:
        assert sentence in cloud_policy.FAST_EXPLAINED


def test_set_up_shows_two_sentences_of_the_fast_explanation_and_folds_all_of_it(app):
    page = get(app, "/setup")
    cloud = page.split("<div id='cloud'>", 1)[1].split("</form>", 1)[0]
    assert cloud_policy.FAST_EXPLAINED in folds(cloud)[0]  # every signed word, on the page
    shown = visible(cloud)
    assert " ".join(pages.FAST_SHORT) in shown
    assert "kept up to 2 years" not in shown  # the detail waits in the fold
    # the expert's own statement and the stay-local box are never folded
    assert cloud_policy.ATTESTATION in shown and cloud_policy.CSAM_NOTE in shown

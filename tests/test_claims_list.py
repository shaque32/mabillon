"""The Claims list (/claims): the verdict bar, the Needs you cards and the grouped rows.

Pure checks on the helpers in ui/pages.py that word and size the list; the pages themselves are
rendered from the demo case in tests/test_demo.py and tests/test_first_read_fixes.py.
"""

from __future__ import annotations

import re

from core.review.status import NOT_TESTED, SUPPORTED_AI, SUPPORTED_CHECKED, SUPPORTED_EXPERT
from ui import pages
from ui.css import claims


def test_only_three_labels_are_shortened_and_none_reads_stronger_than_it_is() -> None:
    """A pill shows a label whole unless it is one of three, whose left-out words sit beside the
    pill. Support by the code checks says "not confirmed"; support that rests on the AI
    reviewer keeps its whole label, so its pill never reads as a bare "Supported"."""
    assert pages.short_label(SUPPORTED_EXPERT) == ("Supported", ("expert-confirmed",))
    assert pages.short_label(SUPPORTED_CHECKED) == ("Supported", ("code checks", "not confirmed"))
    assert pages.short_label(NOT_TESTED) == ("Unproven", ("not tested", "no check settles it"))
    assert set(pages.SHORT_LABEL) == {SUPPORTED_EXPERT, SUPPORTED_CHECKED, NOT_TESTED}
    for label in (SUPPORTED_AI, "Contradicted (expert override)", "Support found: do you agree?"):
        assert pages.short_label(label) == (label, ())
    # "not found" is never "did not happen": the short words say what was not done, no more
    own = " ".join(w for _, words in pages.SHORT_LABEL.values() for w in words).lower()
    assert not any(w in own for w in ("guilty", "innocent", "leader", "deleted"))


def test_the_place_is_short_only_for_a_plain_page_and_paragraph() -> None:
    short = pages._place("page 2, paragraph 7")
    assert "<span aria-hidden='true'>p. 2 ¶ 7</span>" in short
    assert "<span class='vh'>page 2, paragraph 7</span>" in short  # the full words stay
    for where in ("pages 1 to 2, paragraph 5", "paragraph not found", "page 1, paragraph #3 (x)"):
        assert pages._place(where) == where


def test_the_bar_has_a_width_class_for_every_share() -> None:
    """A group's width is a class (the page writes no style attribute); every step the page can
    ask for exists in the stylesheet, and a group with a claim never gets no width."""
    steps = {
        int(n) for n in re.findall(r"\.pg-claims \.fx(\d+) \{ flex-grow: (?:\d+); \}", claims.CSS)
    }
    assert steps == set(range(1, pages.BAR_STEPS + 1))
    for total in (1, 23, 60, 61, 500, 5000):
        for n in (1, total // 2 or 1, total):
            assert pages._share(n, total) in steps, (n, total)
    assert pages._share(6, 23) == 6 and pages._share(1, 5000) == 1
    assert pages._share(250, 500) == 30


def test_names_read_as_a_sentence() -> None:
    assert pages._names(["C16"]) == "C16"
    assert pages._names(["C16", "D03"]) == "C16 and D03"
    assert pages._names(["D03", "C05", "C16"]) == "D03, C05 and C16"


def _st(css: str, stale: bool = False):
    from types import SimpleNamespace

    decision = SimpleNamespace(reasons=[], override_note=None)
    return SimpleNamespace(
        css=css,
        stale=stale,
        decision=decision,
        incomplete=False,
        untested=False,
        not_current=False,
        explain_lines=lambda: [],
    )


def test_the_tick_is_only_for_a_current_expert_confirmed_supported():
    from ui import pages

    assert pages._verdict_icon(_st("v-sup")) == "check-ring"
    # a confirmation a later change made not current, and support that rests on anything but
    # an expert's acceptance, never take the confirmed tick
    for st in (_st("v-sup", stale=True), _st("v-supai"), _st("v-supcou")):
        assert pages._verdict_icon(st) != "check-ring"
    assert pages._group_icon("sup", [_st("v-sup"), _st("v-sup")]) == "check-ring"
    for rows in ([_st("v-sup"), _st("v-supai")], [_st("v-sup"), _st("v-sup", stale=True)], []):
        assert pages._group_icon("sup", rows) == "ring"


def test_a_confirmation_that_is_not_current_is_not_counted_as_expert_confirmed():
    from ui import pages

    said = pages._splits([_st("v-sup"), _st("v-sup", stale=True)])
    assert "1 expert-confirmed" in said
    assert "1 expert-confirmed before a later change, not current" in said
    assert "2 expert-confirmed" not in said

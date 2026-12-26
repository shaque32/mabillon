"""One message or call told of in several parts rests on one record (core/audit/claim_one.py), and a
sentence that tells of two is left alone. Every name, number and text is made up."""

from __future__ import annotations

import pytest

from core.audit.claim_who import Reading
from core.audit.record_search import RecordSearch
from tests.test_claim_search_checks import NOOR, OTTO, Phone, part
from tests.test_claim_search_events import _check, _cited

NEW = "one message or call"  # the reason of a part shown from a neighbour
OLD = "not the record the claim means"  # and of one that differs by a neighbour


@pytest.fixture(scope="module")
def case() -> tuple[Phone, dict[str, str]]:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.person("otto", "Otto Lind")
    for app in ("SMS", "Phone", "Line"):
        p.account(NOOR, app, tie="noor")
        p.account(OTTO, app, tie="otto")
    ids = {
        "in928": p.call("03-04 14:28", 120, way="incoming"),
        "out933": p.call("03-04 14:33", 45),
        "missed": p.call("03-04 21:52", 0, way="missed"),
        "lind": p.call("03-04 19:40", 125, way="incoming", far=OTTO),
        "beef": p.message("03-05 14:05", "The roast beef was fantastic", out=True),
        "so": p.message("03-05 14:06", "It was. So was the chicken", far=NOOR),
        "mat": p.message("03-05 20:30", "ur 600 is under the mat", out=True, far=NOOR),
        "door": p.message("03-05 19:00", "its by the door", out=True, far=OTTO),
        "got": p.message("03-05 21:02", "got it, thx", far=NOOR),
    }
    return p, ids


def _answer(case: tuple[Phone, dict[str, str]], *parts: tuple[str, str, str]) -> str:
    """The reason an answer is refused for: each part is its words, its finding and its records."""
    p, ids = case
    claim = " ".join(words for words, _, _ in parts)
    return _check(
        p,
        claim,
        *(part(w, f, *_cited(p, tuple(ids[i] for i in on.split()))) for w, f, on in parts),
    )


@pytest.mark.parametrize(
    "parts",
    [
        # the time of one call, the maker of another
        [("At 2:33 p.m. on March 4, 2026,", "shown", "out933"),
         ("ADEYEMI called QUILL", "shown", "in928"),
         ("and the call went on for two minutes.", "shown", "in928")],
        [("ADEYEMI phoned QUILL at 9:52 p.m. on March 4, 2026,", "shown", "missed"),
         ("and the two numbers were connected for two minutes.", "shown", "in928")],
        [("QUILL placed a call to ADEYEMI at 2:33 p.m. on March 4, 2026,", "shown", "out933"),
         ("lasting 120 seconds.", "shown", "in928")],
        [("The log lists a call at 2:28 p.m. on March 4, 2026,", "shown", "in928"),
         ("from the number 646-555-0133.", "shown", "lind")],
        # the words of one message, the writer or the time of the next
        [("ADEYEMI messaged QUILL", "shown", "so"),
         ("at 2:05 p.m. on March 5, 2026,", "shown", "beef"),
         ("that the roast beef was fantastic.", "shown", "beef")],
        [("QUILL texted ADEYEMI at 8:30 p.m. on March 5, 2026,", "shown", "mat"),
         ("that his money was by the door.", "shown", "door")],
        [("ADEYEMI told QUILL that he had got it,", "shown", "got"),
         ("in a text message sent at 2:06 p.m. on March 5, 2026.", "shown", "so")],
    ],
)  # fmt: skip
def test_a_clause_pieced_together_from_two_records_is_refused(
    case: tuple[Phone, dict[str, str]], parts: list[tuple[str, str, str]]
) -> None:
    got = _answer(case, *parts)
    assert NEW in got or "one call are those of one record" in got


@pytest.mark.parametrize(
    "parts",
    [
        [("At 2:28 p.m. on March 4, 2026,", "shown", "in928"),
         ("ADEYEMI called QUILL", "shown", "in928"),
         ("and the call went on for two minutes.", "shown", "in928")],
        [("ADEYEMI called QUILL at 2:28 p.m. on March 4, 2026, for two minutes,", "shown", "in928"),
         ("and QUILL called back at 2:33 p.m.", "shown", "in928 out933")],
        [("Within five minutes of ADEYEMI's calling at 2:28 p.m. on March 4, 2026,", "shown",
          "in928 out933"),
         ("QUILL phoned ADEYEMI for 45 seconds.", "shown", "out933")],
        [("Calls passed between QUILL and ADEYEMI on March 4, 2026,", "shown", "in928 out933"),
         ("at 2:28 p.m.", "shown", "in928"), ("and at 2:33 p.m.", "shown", "out933")],
        [("QUILL texted ADEYEMI on March 5, 2026, that the roast beef was fantastic", "shown",
          "beef"),
         ("and that 600 was under the mat.", "shown", "mat")],
        [("QUILL texted ADEYEMI of the roast beef at 2:05 p.m. on March 5, 2026,", "shown", "beef"),
         ("and she wrote that it was, as was the chicken.", "shown", "so")],
        # a wrong detail, judged by the very record
        [("ADEYEMI called QUILL at 2:28 p.m. on March 4, 2026,", "shown", "in928"),
         ("for 45 seconds.", "differs", "in928")],
    ],
)  # fmt: skip
def test_one_record_or_two_events_are_let_through(
    case: tuple[Phone, dict[str, str]], parts: list[tuple[str, str, str]]
) -> None:
    got = _answer(case, *parts)
    assert NEW not in got
    assert OLD not in got


@pytest.mark.parametrize(
    "parts",
    [
        [("QUILL notified ADEYEMI by text on the evening of March 5, 2026, that 600 was", "shown",
          "mat"),
         ("under the mat,", "differs", "door"),
         ('and ADEYEMI answered "got it, thx" at 9:02 p.m.', "shown", "got")],
        [("QUILL dialed ADEYEMI at 2:33 p.m. on March 4, 2026,", "shown", "out933"),
         ("for 45 seconds.", "differs", "in928")],
        [("On March 5, 2026, at 2:05 p.m.,", "differs", "door"),
         ('QUILL sent ADEYEMI a text saying "The roast beef was fantastic."', "shown", "beef")],
    ],
)  # fmt: skip
def test_a_right_detail_does_not_differ_by_a_neighbour(
    case: tuple[Phone, dict[str, str]], parts: list[tuple[str, str, str]]
) -> None:
    assert _answer(case, *parts)


def test_a_side_one_record_leaves_blank_is_not_filled_in_from_another() -> None:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.account(NOOR, "Line", tie="noor")
    blank = p.call("03-04 14:38", 100, app="Line", far=None)
    near = p.message("03-04 14:36", "ringing u now", app="Line", out=True)
    who, when = "QUILL placed a Line call to ADEYEMI", " at 2:38 p.m. on March 4, 2026."
    got = _check(p, who + when, part(who, "shown", *_cited(p, (blank, near))),
                 part(when, "shown", blank))  # fmt: skip
    assert "does not say who that side was" in got
    who, far = "QUILL placed a Line call", " to ADEYEMI"
    right = _check(p, who + far + when, part(who, "shown", blank), part(far, "open", blank),
                   part(when, "shown", blank))  # fmt: skip
    assert right == ""


def test_the_minute_the_claim_gives_is_that_of_the_call_the_other_way() -> None:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.account(NOOR, "Phone", tie="noor")
    came = p.call("03-04 10:27", 100, way="incoming")
    went = p.call("03-04 10:30", 102)
    who, at = "ADEYEMI called QUILL", " at 10:30 a.m. on March 4, 2026."
    assert went in _check(p, who + at, part(who, "shown", came), part(at, "shown", came))
    who = "QUILL called ADEYEMI"
    assert _check(p, who + at, part(who, "shown", went), part(at, "shown", went)) == ""
    near = " at about 10:30 a.m. on March 4, 2026."
    who = "ADEYEMI called QUILL"
    assert _check(p, who + near, part(who, "shown", came), part(near, "shown", came)) == ""


@pytest.mark.parametrize(
    ("claim", "whose"),
    [
        ('QUILL texted ADEYEMI of coils, and upon her asking, "which?" he said "ours."', None),
        ("Upon ADEYEMI's asking about it, QUILL said it was done.", "ADEYEMI"),
        ("ADEYEMI, giving the name Sam, asked QUILL for work.", "ADEYEMI"),
    ],
)
def test_who_asked_is_whoever_the_words_before_it_say(claim: str, whose: str | None) -> None:
    p = Phone()
    p.person("noor", "Noor Adeyemi")
    p.account(NOOR, tie="noor")
    read = Reading(RecordSearch(p.conn), claim)
    who = next(v.subject for v in read.verbs if v.word.startswith("ask"))
    assert (claim[who.start : who.end] if who else None) == whose  # type: ignore[union-attr]

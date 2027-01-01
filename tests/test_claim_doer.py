"""Who sent, received, called, used, owns or is behind something (core/audit/claim_doer.py), from
the model's answer to the verdict after one expert's Accept.

One rule: a place for somebody takes a name an expert tied to that side of the record, the whole
number or handle the record stores there, or a word that names nobody. What an address, a handle, a
saved contact or the message itself spells ties no person to an account."""

from __future__ import annotations

from typing import NamedTuple

import pytest

from core.contracts import ClaimType, Verdict
from tests import test_claim_who_by_words as by_words
from tests.test_claim_search_checks import Phone, part
from tests.test_claim_who_by_words import FAR, KNOWN, SAID, TIED, UNKNOWN


class Case(NamedTuple):
    far: str = FAR
    app: str = "SMS"
    saved: str = ""
    said: str = SAID


EMAIL = Case("toby.m88@gmail.com", "iMessage")
HANDLE = Case("tobymarsh88", "Instagram")
SAVED = Case(saved="Toby Marsh")
ITS_TOBY = Case(said="its toby the plug, need 300 tonight")
CASES = [Case(), EMAIL, HANDLE, SAVED, ITS_TOBY]


@pytest.fixture
def ask(monkeypatch: pytest.MonkeyPatch):
    """What an Accept makes of a sentence about one text that came to QUILL's phone."""
    made: dict[tuple[Case, str, bool], tuple[Phone, str]] = {}

    def run(
        text: str,
        finding: str = "shown",
        case: Case = CASES[0],
        toby: str = UNKNOWN,
        out: bool = False,
        kind: ClaimType = ClaimType.EVENT,
    ) -> Verdict:
        if (case, toby, out) not in made:
            p = Phone()
            if case.saved:
                p.conn.execute(
                    "INSERT OR REPLACE INTO contacts"
                    " VALUES ('contact:p1:0','p1','k0','dev:p1',?,?)",
                    (case.saved, case.far),
                )
            m = p.message("03-04 10:00", case.said, far=case.far, app=case.app, out=out)
            if toby != UNKNOWN:
                p.person("toby", "Toby Marsh")
            if toby == TIED:
                p.account(case.far, case.app, tie="toby")
            made[case, toby, out] = (p, m)
        monkeypatch.setattr(by_words, "SAID", case.said)
        p, m = made[case, toby, out]
        return by_words.verdict(p, text.format(far=case.far), finding, m, kind)

    return run


FOUND = [  # the duet's review of 9a6f466f
    (EMAIL, "Toby's account {far} texted QUILL."),
    (EMAIL, "QUILL got a text from {far}, which is toby."),
    (EMAIL, "{far}, i.e. toby, texted QUILL."),
    (EMAIL, "Toby, who used {far}, texted QUILL."),
    (EMAIL, "It was Toby who texted QUILL from {far}."),
    (EMAIL, "toby texted QUILL."),
    (EMAIL, "The sender toby asked for 300."),
    (EMAIL, "Toby is behind {far}."),
    (EMAIL, "toby owns {far}."),
    (EMAIL, "QUILL got a text asking for 300 from toby."),
    (HANDLE, "Toby used {far} to text QUILL."),
    (HANDLE, "{far}, i.e. Marsh, texted QUILL."),
    (HANDLE, "{far} (Toby) texted QUILL."),
    (HANDLE, "{far} = Toby."),
    (SAVED, "The sender, Toby, asked for 300."),
    (SAVED, "The text asking for 300 came from Toby."),
    (SAVED, "QUILL's contact Toby texted QUILL."),
    (ITS_TOBY, "Toby texted QUILL."),
    (ITS_TOBY, "toby asked for 300."),
    (ITS_TOBY, "The text came from toby."),
    (ITS_TOBY, "QUILL got a text saying 300 was needed by toby."),
    (CASES[0], "QUILL saw the help ask for 300."),
    (CASES[0], "A plea for 300 from the longer landed on QUILL's phone."),
    (CASES[0], "The user texted QUILL as the carrier."),
    (CASES[0], "QUILL saw the connect ask for 300."),
    (CASES[0], "QUILL got a text from the connect."),
    (CASES[0], "The sender was the source."),
    (CASES[0], "mark texted QUILL."),
    (CASES[0], "A text went to QUILL from rose."),
    (CASES[0], "QUILL's oak texted QUILL."),
]


@pytest.mark.parametrize(("case", "text"), FOUND)
def test_letters_in_a_record_tie_nobody_to_an_account(ask, case: Case, text: str) -> None:
    for toby in (UNKNOWN, KNOWN):
        for finding in ("shown", "differs"):
            for kind in (ClaimType.EVENT, ClaimType.IDENTITY, ClaimType.COMMUNICATION):
                got = ask(text, finding, case, toby, kind=kind)
                assert got is Verdict.UNPROVEN, (toby, finding, kind)


PLACES = [
    "{w} texted QUILL.", "{w} asked QUILL for 300.", "{w} was asking for 300.",
    "{w} sent the text asking for 300.", "The sender was {w}.", "The sender, {w}, asked for 300.",
    "The sender must be {w}.", "QUILL got a text from {w}.", "QUILL got a text by {w} on March 4.",
    "QUILL got a text asking for 300 from {w}.", "QUILL received {w}'s text.",
    "It was {w} who texted QUILL.", "{far} is {w}.", "{far} belongs to {w}.",
    "{far}, used by {w}, texted QUILL.", "{far}, i.e. {w}, texted QUILL.",
    "{far} ({w}) texted QUILL.", "Behind the text asking for 300 was {w}.",
    "A text went from {w} to QUILL.", "{w} and QUILL were in touch.",
    "There was 1 text between QUILL and {w} on March 4.", "QUILL saw {w} ask for 300.",
    "Incoming text, {w}.", "As {w} put it, 300 was needed.", "The request came in from {w}.",
]  # fmt: skip
WORDS = [
    "Toby", "toby", "Toby Marsh", '"Toby"', "the oak", "the connect", "the prior", "the quiet one",
    "moose", "red", "CW-1", "the BUYER", "number two", "QUILL's cousin", "somebody named Toby",
]  # fmt: skip


@pytest.mark.parametrize("word", WORDS)
def test_no_place_for_somebody_takes_a_word_nobody_tied(ask, word: str) -> None:
    for case in CASES:
        for place in PLACES:
            for finding in ("shown", "differs"):
                text = place.replace("{w}", word)
                assert ask(text, finding, case) is Verdict.UNPROVEN, (case, text, finding)


TO = [
    "QUILL texted {w}.", "QUILL asked {w} for 300.", "QUILL sent {w} a text.",
    "QUILL's text went to {w}.", "QUILL's one text on March 4 was to {w} about 300.",
    "QUILL told {w} that 300 was needed.",
]  # fmt: skip


@pytest.mark.parametrize("word", WORDS)
def test_nor_does_a_place_for_who_received_it(ask, word: str) -> None:
    for place in TO:
        for finding in ("shown", "differs"):
            text = place.replace("{w}", word)
            assert ask(text, finding, out=True) is Verdict.UNPROVEN, (text, finding)


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("name", ["Toby", "Toby Marsh", "Marsh"])
def test_the_name_passes_once_an_expert_tied_it(ask, case: Case, name: str) -> None:
    for place in (
        "{w} texted QUILL.", "The sender, {w}, asked for 300.", "{w} asked QUILL for 300.",
        "QUILL got a text from {w}.", "The text asking for 300 came from {w}.",
    ):  # fmt: skip
        assert ask(place.replace("{w}", name), case=case, toby=TIED) is Verdict.SUPPORTED, place


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize(
    "text",
    [
        "{far} texted QUILL.", "{far} texted QUILL asking for 300.", "The sender asked for 300.",
        "QUILL got a text from {far}.", "The user of {far} asked QUILL for 300.",
        "QUILL received a text asking for 300.", "The text asking for 300 was sent by {far}.",
        "Somebody texted QUILL.", "The phone received a text from {far}.",
    ],
)  # fmt: skip
def test_a_whole_number_or_handle_and_a_word_that_names_nobody_pass(
    ask, case: Case, text: str
) -> None:
    assert ask(text, case=case) is Verdict.SUPPORTED


@pytest.mark.parametrize(
    "text",
    [
        "QUILL texted {far}.", "QUILL asked {far} for 300.", "QUILL sent {far} a text.",
        "QUILL asked someone for 300.", "QUILL texted the user of {far}.",
    ],
)  # fmt: skip
def test_so_they_do_for_who_received_it(ask, text: str) -> None:
    assert ask(text, out=True) is Verdict.SUPPORTED


@pytest.mark.parametrize("title", ["Ms.", "Mr.", "Dr.", "Sr."])
def test_a_title_before_a_tied_last_name_may_mean_somebody_else(ask, title: str) -> None:
    assert ask("Marsh texted QUILL.", toby=TIED) is Verdict.SUPPORTED
    assert ask(f"{title} Marsh texted QUILL.", toby=TIED) is Verdict.UNPROVEN


WHEN = [
    "The text asking for 300 was sent {}.", "QUILL got a text asking for 300 {}.",
    "+16465550133 texted QUILL asking for 300 {}.", "+16465550133 texted QUILL {}, asking for 300.",
]  # fmt: skip


@pytest.mark.parametrize(
    ("when", "right"),
    [
        *((x, False) for x in (
            "on Thu", "on thu", "in the P.M", "at 3ish", "at 3 ish", "on a Sun", "on a weekend",
            "at tea time", "at lunch", "after dark", "on March 5",
        )),
        *((x, True) for x in ("on Wed", "on Wednesday", "at 10", "at 10:00 a.m", "on March 4")),
    ],
)  # fmt: skip
def test_a_time_that_ends_the_sentence_is_the_claims_own(when: str, right: bool) -> None:
    """The text came on Wednesday, March 4, at 10:00 a.m. Where the time stands changes nothing."""
    p, m, _ = by_words.phone()
    for place in WHEN:
        text = place.format(when)
        why = p.refused(text, part(text, "shown", (m, SAID)))
        assert (why == "") is right, (text, why)


@pytest.mark.parametrize("day", ["Sunday", "Sat", "Friday", "March"])
def test_a_day_that_does_something_is_a_name(ask, day: str) -> None:
    for text in (f"{day} texted QUILL.", f"{day} asked QUILL for 300."):
        for finding in ("shown", "differs"):
            assert ask(text, finding) is Verdict.UNPROVEN, text


NICKNAMES = ["Smoke", "smoke", "Tiny", "Ghost", "Primo", "Guerito", "the plug", "my cousin"]
ENDS = [
    "{w} asked QUILL for 300.", "{w} needed 300.", "The author of the text was {w}.",
    "The text asking for 300 was {w}'s.", "The text that asked for 300 was {w}'s.",
    "A text saying 300 was needed was {w}'s.", "The text asking for 300 had been {w}'s.",
    "The text asking for 300 belonged to {w}.", "The text asking for 300 was that of {w}.",
    "The text asking for 300 was one of {w}'s.", "The text asking for 300 was the work of {w}.",
    "The text asking for 300 turned out to be {w}'s.", "The text asking for 300 was {w}.",
    "QUILL, in a text with {w}, was asked for 300.", '"need 300 asap" ({w}).',
    '"need 300 asap" - {w} to QUILL.', "QUILL got a text asking for 300 asap by {w}.",
]  # fmt: skip


@pytest.mark.parametrize("word", NICKNAMES)
def test_what_the_message_itself_says_names_nobody_outside_what_it_says(ask, word: str) -> None:
    case = Case(said=f"its {word.lower()} need 300 asap")
    for place in ENDS:
        text = place.format(w=word)
        text = text[0].upper() + text[1:] if word[:3] in ("the", "my ") else text
        for finding in ("shown", "differs"):
            assert ask(text, finding, case) is Verdict.UNPROVEN, text


@pytest.mark.parametrize(
    "text",
    [
        "The text asking for 300 was QUILL's.", "The text asking for 300 was Toby's.",
        "The text that asked for 300 was Toby Marsh's.", "The text asking for 300 came from Toby.",
        "The text asking for 300 was sent by Toby.", "Toby told QUILL that smoke needed 300.",
    ],
)  # fmt: skip
def test_the_same_ends_take_a_tied_name(ask, text: str) -> None:
    """QUILL received the text, so it is hers only as a claim that differs."""
    case = Case(said="smoke need 300 asap")
    got = ask(text, "differs" if "QUILL's" in text else "shown", case, TIED)
    assert got is not Verdict.UNPROVEN, text

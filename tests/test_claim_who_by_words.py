"""Every word of a part that stands for somebody, by the word and not by the grammar
(core/audit/claim_words.py), from the model's answer to the verdict after one expert's Accept.

The phone is made up. One text and one call came to QUILL's phone from +16465550133, which nobody
tied to a person. So no claim that says whose that number is, or who asked, may come out Supported
or Contradicted."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.audit import claim_search as cs
from core.audit import claim_words, rules
from core.audit import parts_of_claim as poc
from core.contracts import (
    Claim,
    ClaimStatus,
    ClaimType,
    PartAction,
    PartDecision,
    Verdict,
)
from tests.test_claim_search_checks import Phone, part

FAR = "+16465550133"
SAID = "need 300 tonight"
UNKNOWN, KNOWN, TIED = "unknown", "known", "tied"
NOW = "2026-01-01T00:00:00Z"


def phone(toby: str = UNKNOWN) -> tuple[Phone, str, str]:
    """A phone, its text and its call, and what the case knows of a Toby."""
    p = Phone()
    m, c = (
        p.message("03-04 10:00", SAID, far=FAR),
        p.call("03-06 11:00", 60, way="incoming", far=FAR),
    )
    if toby != UNKNOWN:
        p.person("toby", "Toby Marsh")
    if toby == TIED:
        p.account(FAR, tie="toby")
        p.account(FAR, "Phone", tie="toby")
    return p, m, c


def verdict(
    p: Phone, text: str, finding: str, rid: str, kind: ClaimType = ClaimType.EVENT
) -> Verdict:
    """What one Accept of an answer makes of a claim: the answer as the model gives it, through
    the checks, the re-run's reader, the expert and the rules."""
    claim = Claim(
        id="C1", paragraph_id="p", text=text, claim_type=kind, status=ClaimStatus.ACCEPTED
    )
    cited = (rid, SAID) if rid.startswith("msg:") else (rid, "")
    reply = json.dumps({"answer": {"parts": [part(text, finding, cited)]}})
    out, _ = cs.replay(p.conn, claim, "0" * 32, [(reply, "ok", None)])
    log = poc.Logged(
        cs.answer_entry(p.conn, out), tuple(cs.round_entry(out, r) for r in out.rounds)
    )
    parts = []
    for x in poc.Reader(p.conn).parts(claim, log) if out.answer else ():
        yes = PartDecision(
            part_id=x.id,
            reviewer_kind="expert",
            reviewer="expert:Dana Reyes",
            action=PartAction.ACCEPT,
            finding=None,
            reason="",
            decided_at_utc=datetime(2026, 12, 25, tzinfo=UTC),
        )
        parts.append(type(x).model_validate({**x.model_dump(), "decisions": (yes,)}))
    return rules.decide_verdict(claim, [], [], [], [], "run:test", claim_parts=parts).verdict


def held(p: Phone, text: str, rid: str, findings: tuple[str, ...] = ("shown", "differs")) -> None:
    for finding in findings:
        for kind in (ClaimType.EVENT, ClaimType.IDENTITY, ClaimType.COMMUNICATION):
            assert verdict(p, text, finding, rid, kind) is Verdict.UNPROVEN, (text, finding, kind)


WHOSE = """Toby is the user of +16465550133.
Toby was the user of +16465550133.
Toby used +16465550133.
Toby owned +16465550133.
Toby had +16465550133.
Toby was +16465550133.
Toby texted QUILL.
Toby asked QUILL for 300.
Toby texted QUILL from +16465550133.
QUILL got a text from Toby.
QUILL got a text from toby at +16465550133.
A text from +16465550133, Toby's number, asked for 300.""".splitlines()


@pytest.mark.parametrize("toby", [UNKNOWN, KNOWN])
@pytest.mark.parametrize("text", WHOSE)
def test_a_name_nobody_tied_to_the_record_is_open_wherever_it_stands(text: str, toby: str):
    p, m, _ = phone(toby)
    held(p, text, m)


def test_a_wrong_first_name_before_the_right_last_one_is_open():
    p, m, _ = phone(TIED)
    for first in ("May", "Eve", "June", "Will", "Otto"):
        held(p, f"{first} Marsh texted QUILL.", m, ("shown",))


def test_the_same_name_is_shown_once_an_expert_tied_it():
    p, m, c = phone(TIED)
    for text, rid in (
        ("Toby texted QUILL.", m),
        ("Toby asked QUILL for 300.", m),
        ("QUILL got a text from Toby.", m),
        ("Toby called QUILL.", c),
    ):
        assert verdict(p, text, "shown", rid) is Verdict.SUPPORTED, text


OTHER_SIDE = """The text asking for 300 was sent by QUILL.
The text asking for 300 came from QUILL.
The text asking for 300 was written by QUILL.
The message asking for 300 was QUILL's.
The sender, QUILL, asked for 300.
The text that asked for 300 was sent by QUILL.
QUILL needed 300.
300 was needed by QUILL.
QUILL was in need of 300.
QUILL was the one asking for 300.
According to QUILL, 300 was needed.
"need 300 tonight," wrote QUILL.
QUILL is seen asking for 300.
QUILL did the asking.
A list by QUILL asked for 300.
The log shows a text from QUILL asking for 300.
The message recorded from QUILL asked for 300.
QUILL texted from +16465550133.""".splitlines()


@pytest.mark.parametrize("text", OTHER_SIDE)
def test_who_did_it_passes_only_from_the_side_the_record_has_them_on(text: str):
    p, m, _ = phone()
    held(p, text, m)


def test_a_phone_did_not_send_what_it_received():
    p, m, c = phone()
    for text, rid in (
        ("The phone sent a text asking for 300.", m),
        ("The text asking for 300 came from +16465550111.", m),
        ("The phone placed a call.", c),
    ):
        held(p, text, rid, ("shown",))
    for text, rid in (
        ("The phone received a text asking for 300.", m),
        ("The text asking for 300 was sent by +16465550133.", m),
        ("QUILL received a text asking for 300.", m),
        ("QUILL got a text from +16465550133.", m),
        ("QUILL answered a call from +16465550133.", c),
        ("QUILL's phone logged a call from +16465550133.", c),
    ):
        assert verdict(p, text, "shown", rid) is Verdict.SUPPORTED, text


PARTY = """It fell to {0} to ask QUILL for 300.
The text shows {0}'s need for 300.
As {1}, the user texted QUILL.
The user, {1} by trade, texted QUILL.
QUILL had {0}'s request for 300.
{0} texted QUILL.
Nobody but {0} texted QUILL.""".splitlines()


@pytest.mark.parametrize("word", ["defendant", "burglar", "courier", "plumber", "girlfriend"])
@pytest.mark.parametrize("text", PARTY)
def test_a_word_for_a_person_is_open_wherever_it_stands(text: str, word: str):
    p, m, _ = phone()
    said = text.format(f"the {word}", f"a {word}")
    held(p, said[0].upper() + said[1:], m)


@pytest.mark.parametrize(
    "text",
    """The affiant let QUILL know by text that 300 was needed.
A police officer tapped QUILL for 300.
The FBI texted QUILL.
The text asking for 300 was sent by a detective.
The judge's request for 300 reached QUILL.
His date asked QUILL for 300.
The caller was his date.
The prior asked QUILL for 300.
The text to QUILL came from the unknown.
The words are his carrier's.
The recipient asked QUILL for 300.
QUILL was texted by Jan.
May needed 300.
The words are April's.
The text to QUILL can be attributed to My.
Number 12 texted QUILL.
T. texted QUILL.""".splitlines(),
)
def test_a_word_with_another_everyday_use_is_open_where_it_is_a_party(text: str):
    """Who speaks of the records, "the affiant", or a thing, "a date", made one of the two sides."""
    p, m, _ = phone()
    held(p, text, m)


RECEIVED_IT = """the phone's user
the user of this device
the user of the phone
Exhibit 4
Device A
Phone 1
the Target Phone
Target Phone 1
the seized iPhone""".splitlines()


@pytest.mark.parametrize("who", RECEIVED_IT)
def test_the_phone_that_received_it_did_not_send_it(who: str):
    p, m, c = phone()
    said = who[0].upper() + who[1:]
    for text in (
        f"{said} asked for 300.",
        f"{said} texted +16465550133.",
        f"The text asking for 300 came from {who}.",
        f"The sender was {who}.",
    ):
        held(p, text, m)
    held(p, f"{said} placed a call.", c)
    out = p.message("03-05 10:00", SAID, out=True, far=FAR)
    assert verdict(p, f"{said} texted +16465550133.", "shown", out) is Verdict.SUPPORTED


def test_which_way_the_phone_itself_was_on_a_record_is_the_records_own():
    """The record says that this phone received it. So "the phone" as its sender differs from it,
    and whoever used the phone may have asked from another one."""
    p, m, _ = phone()
    assert verdict(p, "The phone texted +16465550133.", "differs", m) is Verdict.CONTRADICTED
    held(p, "The phone texted +16465550133.", m, ("shown",))


UNDER_A_NAME = """the subscriber of +16465550133
the registered user of +16465550133
the person registered to +16465550133
the account holder of +16465550133
the subscriber
Deft.
Def.
Vic.
Resp.
Wit.
Susp.
Unsub.""".splitlines()


@pytest.mark.parametrize("who", UNDER_A_NAME)
def test_whose_name_a_number_is_under_and_a_role_cut_short_are_open(who: str):
    p, m, _ = phone()
    said = who[0].upper() + who[1:]
    for text in (f"{said} asked for 300.", f"{said} texted QUILL.", f"QUILL was texted by {who}"):
        held(p, text, m)


DEEDS = """paid
sold 300 to
owed
threatened
lied to
conspired with
negotiated with
arranged a deal with
coordinated with
planned a deal with
begged
demanded 300 from
agreed with""".splitlines()


@pytest.mark.parametrize("did", DEEDS)
def test_a_deal_or_a_crime_is_open_unless_the_message_has_a_word_of_it(did: str):
    p, m, _ = phone()
    out = p.message("03-05 10:00", SAID, out=True, far=FAR)
    held(p, f"The sender {did} QUILL.", m)
    held(p, f"QUILL {did} +16465550133.", out)


def test_two_arranged_something_only_where_both_wrote():
    p, m, _ = phone(TIED)
    back = p.message("03-04 10:05", "ok, at the yard", out=True, far=FAR)
    claim = "QUILL and Toby Marsh arranged a time by text."
    both = part(claim, "shown", (m, SAID), (back, "ok, at the yard"))
    assert p.refused(claim, both) == ""
    held(p, claim, m, ("shown",))


def test_a_deed_the_message_itself_names_is_read():
    p, _, _ = phone()
    m = p.message("03-05 10:00", "i beg you, 300", far=FAR)
    for did, fine in (("begged", True), ("threatened", False)):
        claim = f"The sender {did} QUILL for 300."
        assert (p.refused(claim, part(claim, "shown", (m, "i beg you, 300"))) == "") is fine


@pytest.mark.parametrize(
    "text",
    """According to the examiner, QUILL received a text asking for 300.
The detective noted that QUILL received a text asking for 300.
A forensic examiner found that QUILL received a text asking for 300.""".splitlines(),
)
def test_the_same_word_is_read_where_it_is_none(text: str):
    p, m, _ = phone()
    assert verdict(p, text, "shown", m) is Verdict.SUPPORTED


WRONG_TIMES = """on Thu
at 3ish
in the P.M.
at 3
at 3 o'clock
at 3p
after dark
on a Sun
at suppertime
late in the day
in the wee hours
mid-month""".splitlines()


@pytest.mark.parametrize("when", WRONG_TIMES)
def test_a_time_in_any_spelling_is_compared_or_open(when: str):
    p, m, _ = phone()
    held(p, f"+16465550133 texted QUILL {when}, asking for 300.", m, ("shown",))
    for stored in (None, "1970-01-01T00:00:00Z"):
        p.conn.execute("UPDATE messages SET ts_utc = ? WHERE id = ?", (stored, m))
        held(p, f"+16465550133 texted QUILL {when}, asking for 300.", m)


@pytest.mark.parametrize("when", ["on Wed", "at 10ish", "in the A.M.", "at 10"])
def test_a_right_time_in_a_short_spelling_is_shown_on_a_dated_record_alone(when: str):
    p, m, _ = phone()
    text = f"+16465550133 texted QUILL {when}, asking for 300."
    assert not p.refused(text, part(text, "shown", (m, SAID)))
    p.conn.execute("UPDATE messages SET ts_utc = NULL WHERE id = ?", (m,))
    held(p, text, m)


def test_each_word_list_is_in_the_package_with_its_license():
    at = Path(claim_words.__file__).parent / "words"
    names = {x.stem for x in at.glob("*.txt")} - {"LICENSES"}
    said = (at / "LICENSES.txt").read_text("utf-8")
    assert names == {"people", "times", "telling", "english", "first_names"}
    for name in names:
        words = (at / f"{name}.txt").read_text("utf-8").splitlines()
        assert f"{name}.txt" in said and words == sorted(set(words)) and len(words) > 500
    assert "Princeton University" in said and "Kevin Atkinson" in said
    assert '"words/*.txt"' in (at.parents[2] / "pyproject.toml").read_text("utf-8")

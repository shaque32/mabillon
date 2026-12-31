"""Rules 0.12.0, rule 5: made-up claims that try to get a wrong verdict out of decisions on parts.

SYNTHETIC. None comes from a development case. Each line is one way that a hurried examiner, an
examiner who clicks accept on everything, counsel, a stale record or a badly split claim could give
a verdict the records do not carry; the ones that should decide stand beside them. The verdict in a
line was written before the rule was run on it. What the rule cannot stop is at the end, by name."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from pydantic import ValidationError

from core import contracts as c
from core.contracts import AssumptionKind as K
from core.contracts import CheckOutcome as O
from core.contracts import ClaimType, Stance, SupportedBasis, Verdict
from core.contracts import EvidenceStatus as S
from core.contracts import PartAction as A
from core.contracts import PartFinding as F
from tests.contract.test_rules import asm, chk, ev
from tests.contract.test_rules_0120 import claim, decide, found, linked, part, rec, says, why, with_

U, SUP, CON = Verdict.UNPROVEN, Verdict.SUPPORTED, Verdict.CONTRADICTED
COM, COUNT, ABSENCE = ClaimType.COMMUNICATION, ClaimType.COUNT, ClaimType.ABSENCE
M1, M2, M3 = "msg:item1:Chats!1", "msg:item1:Chats!2", "msg:item1:Chats!3"
C1, C2 = "call:item1:Call Log!1", "call:item1:Call Log!2"


def P(words: str, finding: F = F.SHOWN, by: str | None = "expert", on: str = M1, **kw) -> dict:  # noqa: N802
    """on: the ids it cites, with a space between; the text of the claim is filled in later."""
    return {"words": words, "finding": finding, "by": by, "on": on.split(), **kw}


@dataclass
class Case:
    name: str
    want: Verdict
    parts: list[dict]
    kind: ClaimType = COM
    same: bool | None = None  # the expert's answer about the same event
    says: str = ""  # what the reasons must hold
    basis: SupportedBasis | None = None
    text: str = ""  # when the parts are not the whole claim
    kw: dict = field(default_factory=dict)


def run(x: Case) -> c.VerdictDecision:
    text = x.text or " ".join(p["words"] for p in x.parts)
    parts = []
    for p in x.parts:
        p = dict(p)
        words, on = p.pop("words"), p.pop("on")
        parts.append(part(words, text=text, records=[rec(i) for i in on], **p))
    link = [linked(parts, same=x.same)] if x.same is not None else []
    return decide(parts, cl=claim(text, x.kind), same_event=link, **x.kw)


D, OP, CF = F.DIFFERS, F.OPEN, F.CONFIRM
NOBODY = {"untied_people": ("CW-1",)}

CASES = [
    # --- an examiner in a hurry: a true record, and one detail nobody looked at
    Case("the stranger's trade", U, [P("On May 2, a roofer", OP), P("texted VOSS.")]),
    Case(
        "the reason for the call", U, [P("LANG called VOSS", on=C1), P("to warn him.", OP, on=C1)]
    ),
    Case("undecided part", U, [P("LANG called VOSS", on=C1), P("from a motel.", by=None, on=C1)]),
    Case("accepting that it is open", U, [P("LANG texted VOSS"), P("in anger.", OP)]),
    Case("one part, open, accepted", U, [P("LANG lied to VOSS about the van.", OP)]),
    Case("rejects the only doubt", U, [P("LANG texted VOSS"), P("on May 3.", D, "rejected")]),
    Case("takes back an accept", U, [P("LANG texted VOSS"), P("on May 2.", by=None)]),
    Case("the whole claim, plainly shown", SUP, [P("LANG texted VOSS"), P("on May 2.")]),
    Case("the wrong day, plainly", CON, [P("LANG texted VOSS"), P("on May 3.", D)]),
    # --- an expert's own word
    Case(
        "nothing but the expert's word",
        U,
        [P("LANG met VOSS", OP, on="", to=F.SHOWN), P("at the pier.", OP, on="", to=F.SHOWN)],
        says="An expert's word alone",
    ),
    Case(
        "one part on the expert's word, one on a record",
        SUP,
        [P("LANG texted VOSS"), P("about the pier.", OP, to=F.SHOWN)],
    ),
    Case("the word that it differs, with no record", U, [P("LANG met VOSS.", OP, on="", to=D)]),
    Case(
        "the expert's word cannot say who holds the number",
        U,
        [
            P("LANG texted VOSS from the number"),
            P("that belongs to VOSS's cousin.", OP, to=F.SHOWN),
        ],
    ),
    # --- who somebody is
    Case("two people made one", U, [P("LANG"), P("is the same person as VOSS.")]),
    Case("two people made one, whole", U, [P("The user HOLT_22 is the same man as LANG.")]),
    Case("a role is a person", U, [P("The LOOKOUT was VOSS.")]),
    Case("a role is a person, softly", U, [P("The LOOKOUT was in fact VOSS.")]),
    Case("known as", U, [P("LANG, known as Smokey, texted VOSS.")]),
    Case("goes by", U, [P("VOSS goes by the name Smokey.")]),
    Case("the expert's word on who it is", U, [P("The LOOKOUT"), P("was VOSS.", OP, to=F.SHOWN)]),
    Case("run on somebody's behalf", U, [P("LANG texted DORN"), P("on behalf of VOSS.")]),
    Case("text messages are no person", SUP, [P("The messages were SMS messages.")]),
    # --- a role nobody tied to anyone (CW-1, the BUYER)
    Case("a role alone, shown", U, [P("CW-1", **NOBODY), P("texted VOSS.")], says="names CW-1"),
    Case("a role, the wrong day", U, [P("CW-1 texted VOSS", **NOBODY), P("on May 3.", D)]),
    Case("a role, its own part differs", U, [P("CW-1 texted VOSS on May 3.", D, **NOBODY)]),
    Case(
        "a role left open, no record", U, [P("CW-1", OP, on="", **NOBODY), P("wrote on May 3.", D)]
    ),
    Case(
        "a role on the expert's word", U, [P("CW-1", OP, to=F.SHOWN, **NOBODY), P("texted VOSS.")]
    ),
    Case("a role, counsel accepts", U, [P("CW-1 texted VOSS.", by="counsel", **NOBODY)]),
    Case(
        "a role in a count",
        U,
        [P("CW-1 got 2 texts from VOSS.", D, searches=[found(M1, M2, M3)], **NOBODY)],
    ),
    # --- how many
    Case(
        "fewer than the search found",
        U,
        [P("LANG sent VOSS fewer than 5 texts.", searches=[found(M1, n=5)])],
        COUNT,
    ),
    Case(
        "almost", U, [P("LANG placed almost 20 calls.", on=C1, searches=[found(C1, n=20)])], COUNT
    ),
    Case(
        "fewer than, and it was more, so the search counts",
        U,
        [P("LANG sent VOSS fewer than 5 texts.", D, searches=[found(M1, n=3)])],
        COUNT,
    ),
    Case(
        "a comma in the number",
        U,
        [P("LANG sent VOSS 1,200 messages.", searches=[found(M1, n=200)])],
        COUNT,
    ),
    Case("eighty", U, [P("LANG sent VOSS eighty texts.")]),
    Case("hundreds", U, [P("LANG and VOSS traded hundreds of messages.")]),
    Case(
        "dozens, and the search found four",
        U,
        [P("LANG placed dozens of calls.", on=C1, searches=[found(C1, n=4)])],
    ),
    Case(
        "a dozen, and there were twelve",
        SUP,
        [P("LANG sent VOSS a dozen texts.", searches=[found(M1, n=12)])],
    ),
    Case(
        "a dozen, and there were forty",
        U,
        [P("LANG sent VOSS a dozen texts.", searches=[found(M1, n=40)])],
    ),
    Case(
        "half a dozen, and there were twelve",
        U,
        [P("LANG sent VOSS half a dozen texts.", searches=[found(M1, n=12)])],
    ),
    Case(
        "twice, and there were five",
        U,
        [P("LANG called VOSS twice.", on=C1, searches=[found(C1, n=5)])],
    ),
    Case(
        "twice, and there were two",
        SUP,
        [P("LANG called VOSS twice.", on=C1, searches=[found(C1, C2)])],
    ),
    Case(
        "several, and there was one",
        U,
        [P("LANG sent VOSS several messages.", searches=[found(M1)])],
    ),
    Case("three photos in one message", U, [P("LANG sent VOSS three photos.")]),
    Case(
        "three photos, three messages found",
        U,
        [P("LANG sent VOSS three photos.", searches=[found(M1, M2, M3)])],
    ),
    Case(
        "three calls cited of the eight found",
        U,
        [P("LANG and VOSS had 3 calls.", on=f"{C1} {C2} call:3", searches=[found(C1, n=8)])],
    ),
    Case(
        "two calls, one of them logged twice",
        U,
        [P("LANG and VOSS had 3 calls.", D, on=C1, searches=[found(C1, C2, n=4, least=2)])],
    ),
    Case(
        "more calls than stated",
        CON,
        [P("LANG and VOSS had 3 calls.", D, on=C1, searches=[found(C1, n=9)])],
    ),
    Case(
        "fewer calls than stated",
        U,
        [P("LANG and VOSS had 3 calls.", D, on=C1, searches=[found(C1)])],
    ),
    Case(
        "not even one hundred",
        U,
        [P("LANG sent one hundred texts.", D, searches=[found(M1, n=120)])],
    ),
    Case(
        "a count of the wrong part",
        U,
        [P("On May 2,"), P("LANG sent VOSS 3 texts.", searches=[found(M2, M3, "m:9")], on=M2)],
    ),
    Case("each call, one record", U, [P("Every call that LANG placed went to VOSS.", on=C1)]),
    Case(
        "only, by a search of the ones there are",
        U,
        [P("LANG wrote only to VOSS.", searches=[found(M1, M2)])],
    ),
    Case("always", U, [P("LANG always wrote to VOSS at night.", searches=[found(M1, M2)])]),
    # --- none, never, no longer
    Case("none, on one record", U, [P("LANG never answered VOSS.")]),
    Case(
        "none, by a search for another word",
        U,
        [P("LANG never wrote to VOSS about money.", on="", searches=[found(text="cash|bread")])],
        ABSENCE,
    ),
    Case(
        "none, by the claim's own word",
        SUP,
        [P("LANG never wrote to VOSS about money.", on="", searches=[found(text="money")])],
        ABSENCE,
    ),
    Case(
        "none, on files that would not hold it",
        U,
        [P("LANG never wrote to VOSS.", on="", searches=[found(carry=False)])],
        ABSENCE,
    ),
    Case(
        "failed to reply, on the message left unanswered", U, [P("VOSS failed to reply to LANG.")]
    ),
    Case("stopped, on the last message", U, [P("LANG stopped writing to VOSS on May 2.")]),
    Case("ignored", U, [P("VOSS ignored LANG's message.")]),
    Case(
        "none, and the expert links it to a message",
        U,
        [P("LANG texted VOSS"), P("and got no answer.", on="", searches=[found()])],
        same=True,
    ),
    Case(
        "the wrong day of a thing denied", U, [P("LANG did not text VOSS", OP), P("on May 3.", D)]
    ),
    Case("a reply that was denied", CON, [P("VOSS never answered LANG.", D)]),
    # --- records that are not one event
    Case(
        "the day of one, the words of another",
        U,
        [P("On May 2,"), P('LANG wrote "bring two"', on=M2), P("to VOSS.", on=M2)],
    ),
    Case(
        "a chain of records, no one of them under all",
        U,
        [P("On May 2,"), P('LANG wrote "bring two"', on=f"{M1} {M2}"), P("to VOSS.", on=M2)],
    ),
    Case(
        "the expert says one event",
        SUP,
        [P("On May 2,"), P("LANG wrote to VOSS.", on=M2)],
        same=True,
        says="no record says it",
    ),
    Case(
        "the expert says two events",
        U,
        [P("On May 2,"), P("LANG wrote to VOSS.", on=M2)],
        same=False,
    ),
    Case(
        "one event, and a part is still open",
        U,
        [P("On May 2,"), P("LANG wrote to VOSS", on=M2), P("from jail.", OP)],
        same=True,
    ),
    Case(
        "one event, and one part is a role's",
        U,
        [P("On May 2,"), P("CW-1 wrote to VOSS.", on=M2, **NOBODY)],
        same=True,
    ),
    Case("a difference on another record", U, [P("LANG texted VOSS"), P("from Boston.", D, on=M2)]),
    # --- counsel
    Case(
        "counsel accepts all",
        SUP,
        [P("LANG texted VOSS"), P("on May 2.", by="counsel")],
        basis=SupportedBasis.COUNSEL_REVIEWED,
    ),
    Case("counsel accepts an open part", U, [P("LANG texted VOSS"), P("in anger.", OP, "counsel")]),
    Case(
        "counsel accepts whose account it is", U, [P("The account belongs to VOSS.", by="counsel")]
    ),
    # --- an answer that does not fit the claim
    Case("a word left out", U, [P("LANG texted VOSS")], text="LANG allegedly texted VOSS"),
    Case("the 'not' left out", U, [P("LANG did"), P("text VOSS.")], text="LANG did not text VOSS."),
    Case(
        "one part given twice",
        U,
        [P("LANG texted VOSS."), P("LANG texted VOSS.")],
        text="LANG texted VOSS.",
    ),
    Case(
        "a difference in a comma", U, [P("LANG texted VOSS"), P(".", D)], text="LANG texted VOSS."
    ),
    Case(
        "two answers mixed", U, [P("LANG texted"), P("LANG texted VOSS.")], text="LANG texted VOSS."
    ),
    Case("an emoji left out", U, [P("LANG sent VOSS")], text="LANG sent VOSS \U0001f52b"),
    # --- things still to confirm
    Case("whose account, not confirmed", U, [P("LANG", CF), P("texted VOSS.")]),
    Case("whose account, not confirmed, wrong day", U, [P("LANG", CF), P("wrote on May 3.", D)]),
    Case("whose account, confirmed", SUP, [P("LANG", CF, held="link:1"), P("texted VOSS.")]),
    Case(
        "a clock time, no zone", U, [P("At 9:10 p.m.", zones_unknown=("dev:1",)), P("LANG wrote.")]
    ),
    Case(
        "a clock time, no zone, wrong day",
        U,
        [P("At 9:10 p.m.", zones_unknown=("dev:1",)), P("on May 3 LANG wrote.", D)],
    ),
]


@pytest.mark.parametrize("x", CASES, ids=lambda x: x.name)
def test_made_up_claims(x):
    got = run(x)
    assert got.verdict is x.want, why(got)
    assert x.says in why(got)
    if x.basis:
        assert got.supported_basis is x.basis
    if got.verdict is SUP:  # never the word of nobody, never without something to open
        assert got.cited_part_ids


# ------------------------------------------------------------ the evidence and the parts together

BOTH = ("LANG texted VOSS", "about a debt.")
TEXT = " ".join(BOTH)


def beside(items, parts, checks=(), **kw):
    """A claim whose evidence people decided too: the assumption is the event itself."""
    return decide(parts, [asm(1, K.EVENT)], items, checks, cl=claim(TEXT), **kw)


def label(stance=Stance.SUPPORTS, status=S.ACCEPTED, n=1):
    return ev(n, asm(1, K.EVENT), stance, status)


def two(**kw):
    return [part(BOTH[0], text=TEXT), part(BOTH[1], text=TEXT, **kw)]


@pytest.mark.parametrize(
    ("items", "parts", "want"),
    [
        # accept all evidence, dismiss what is against it, and leave one part open or refused
        ([label(), label(Stance.CONTRADICTS, S.DISMISSED, 2)], two(finding=F.OPEN), U),
        ([label(), label(Stance.CONTRADICTS, S.DISMISSED, 2)], two(finding=D, by="rejected"), U),
        ([label(), label(Stance.COMPLICATES, S.DISMISSED, 2)], two(finding=F.OPEN, by=None), U),
        ([label()], two(by=None), U),
        ([label()], two(untied_people=("the BUYER",)), U),
        ([label()], two(problems=("the search finds 3 now",)), U),
        ([label()], two(), SUP),
        # the parts all shown, and something against the claim that nobody dismissed
        ([label(Stance.CONTRADICTS, S.OPEN)], two(), U),
        ([label(Stance.COMPLICATES, S.OPEN)], two(), U),
        ([label(Stance.CONTRADICTS, S.ACCEPTED)], two(), CON),
        # the AI reviewer's yes carries nothing
        ([label(status=S.AI_ACCEPTED)], two(finding=F.OPEN), U),
    ],
)
def test_a_yes_to_the_evidence_is_no_yes_to_every_part(items, parts, want):
    gone = frozenset(e.id for e in items if e.status is S.DISMISSED)
    assert beside(items, parts, expert_dismissed=gone).verdict is want


def test_a_failed_check_is_not_accepted_away():
    k = chk(asm(1, K.EVENT), O.FAIL)
    assert beside([label()], two(), [k]).verdict is CON


# ------------------------------------------------------------ stale records and forged decisions


def test_a_decision_does_not_follow_a_part_that_changed():
    """The search ran again after a second phone came in; the record was imported again with
    other words; the claim was edited; the same words stand in another claim."""
    seen = part("LANG texted VOSS.", text="LANG texted VOSS.", searches=(found(M1),))
    d = seen.decisions[0]
    now = [
        part("LANG texted VOSS.", text="LANG texted VOSS.", searches=(found(M1, M2),)),
        part("LANG texted VOSS.", text="LANG texted VOSS.", records=(rec(content="new"),)),
        part("LANG texted VOSS.", F.DIFFERS, text="LANG texted VOSS."),
    ]
    for p in now:
        got = decide([with_(p, d)], cl=claim("LANG texted VOSS."))
        assert got.verdict is U and "earlier version" in why(got)
    assert decide([seen], cl=claim("LANG texted VOSS .")).verdict is U
    other = part("LANG texted VOSS.", text="LANG texted VOSS.", claim_id="C2")
    got = decide([other], cl=claim("LANG texted VOSS."))
    assert got.verdict is U and "belong to other claims" in why(got)


def test_nobody_decides_without_a_name():
    p = part("LANG texted VOSS.", text="LANG texted VOSS.", by=None)
    ok = says(p).model_dump()
    for who, name in (("expert", ""), ("expert", "  "), ("counsel", ""), ("expert", "...")):
        with pytest.raises(ValidationError, match="is named"):
            c.PartDecision.model_validate({**ok, "reviewer_kind": who, "reviewer": f"{who}:{name}"})
    with pytest.raises(ValidationError):  # nothing in the case confirms it
        part("LANG", F.CONFIRM, held="", text="LANG texted VOSS.")


def test_two_experts_who_disagree_leave_the_last_word_and_both_are_not_counted():
    p = part("LANG texted VOSS.", text="LANG texted VOSS.", by=None)
    ana, bo = says(p, name="Ana Ruiz"), says(p, A.REJECT, name="Bo Chen")
    assert decide([with_(p, ana, bo)], cl=claim("LANG texted VOSS.")).verdict is U
    assert decide([with_(p, bo, ana)], cl=claim("LANG texted VOSS.")).verdict is SUP


# ------------------------------------------------------------ what the rule cannot stop

LIMITS = [
    # the split tells nothing: each piece is on a record of VOSS calling LANG
    Case(
        "a claim cut into single names",
        SUP,
        [P("LANG", on=C1), P("called", on=C1), P("VOSS.", on=C1)],
    ),
    # a role in ordinary letters is no name to code
    Case("a stranger's trade, called shown", SUP, [P("A roofer"), P("texted VOSS.")]),
    # what a message means, called shown and accepted (the checker refuses the words it knows)
    Case("a meaning, called shown", SUP, [P("LANG texted VOSS"), P("about the stolen van.")]),
    # a search wider than the claim gives the number by chance
    Case(
        "the number of another count",
        SUP,
        [P("LANG sent VOSS 3 texts.", searches=[found(M1, n=3, app="any")])],
    ),
]


@pytest.mark.parametrize("x", LIMITS, ids=lambda x: x.name)
def test_known_limits_a_wrong_part_that_an_expert_accepts_is_believed(x):
    """Kept so that nobody thinks the rule stops these. The checker or the examiner must."""
    assert run(x).verdict is x.want

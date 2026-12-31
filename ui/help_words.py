"""The words the pages and the report use, each with what it means, in the groups Help lists them
under (ui/help_pages.py).

Each meaning is a statement about Mabillon, so it follows the code it names: the verdict rules
(core/audit/rules.py), what a claim's status rests on (core/review/status.py), the provenance
tiers in CLAUDE.md, and the module that prints the word. A word is spelled as the screen shows
it: a verdict's name is the constant the screen prints, and a page's name is the menu's.

All of it is plain text: the page escapes it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime

from core.audit.rules import RULE_VERSION
from core.casework.cloud import SENT
from core.contracts import (
    Claim,
    ClaimStatus,
    ClaimType,
    SupportedBasis,
    Verdict,
    VerdictDecision,
    verdict_id,
)
from core.report.html import TIER_WORDS
from core.review.status import STALE, ClaimState

# ---------------------------------------------------------------- a verdict's mark


def _claim(
    verdict: Verdict | None, basis: SupportedBasis | None = None, **more: object
) -> ClaimState:
    """A claim with this verdict and nothing else. Help draws its name and mark as Claims draws
    a real one's, so a mark cannot come to mean one thing here and another there."""
    claim = Claim(
        id="C1",
        paragraph_id="p1",
        text="An example.",
        claim_type=ClaimType.COMMUNICATION,
        status=ClaimStatus.ACCEPTED,
    )
    decision = None
    if verdict is not None:
        by_check = basis is SupportedBasis.CHECKED
        cited = verdict is Verdict.SUPPORTED
        decision = VerdictDecision(
            id=verdict_id(claim.id, "run"),
            claim_id=claim.id,
            pipeline_run_id="run",
            verdict=verdict,
            supported_basis=basis,
            rule_version=RULE_VERSION,
            reasons=("An example.",),
            cited_evidence_ids=("e1",) if cited and not by_check else (),
            cited_check_ids=("c1",) if cited and by_check else (),
            decided_at_utc=datetime(2026, 1, 1, tzinfo=UTC),
        )
    return ClaimState(claim, "", claim.id, None, "run", decision, **more)  # type: ignore[arg-type]


# ---------------------------------------------------------------- the words


@dataclass(frozen=True)
class Word:
    name: str  # as the screen spells it
    means: str
    like: ClaimState | None = None  # a claim whose status this is, for the mark it carries
    also: str = ""  # other words people use for it, for Find; not shown

    @property
    def key(self) -> str:
        """Its address on Help: #w-unproven."""
        return "w-" + re.sub(r"[^a-z0-9]+", "-", self.name.casefold()).strip("-")


@dataclass(frozen=True)
class Group:
    key: str  # its address on Help: #g-verdicts
    title: str
    words: tuple[Word, ...]
    line: str = ""  # what its words have in common
    open: bool = False  # drawn open on Help


def _status(like: ClaimState, means: str) -> Word:
    return Word(like.label, means, like)


VERDICTS = Group(
    "verdicts",
    "Verdicts",
    (
        _status(
            _claim(Verdict.SUPPORTED, SupportedBasis.CONFIRMED),
            "Every part the claim needs is backed, and an expert accepted the records that "
            "support it.",
        ),
        _status(
            _claim(Verdict.SUPPORTED, SupportedBasis.CHECKED),
            "Every part the claim needs passed Mabillon's code checks. No AI label, no "
            "reviewer: not expert-confirmed.",
        ),
        _status(
            _claim(Verdict.SUPPORTED, SupportedBasis.COUNSEL_REVIEWED),
            "A defense lawyer, not an expert, accepted some of the support. Work product, not "
            "an expert's opinion.",
        ),
        _status(
            _claim(Verdict.CONTRADICTED),
            "A code check failed on a part the claim needs, or an expert or counsel accepted a "
            "record against it.",
        ),
        _status(
            _claim(Verdict.UNPROVEN),
            "Not established either way. It does not mean the claim is false.",
        ),
        _status(
            _claim(Verdict.UNPROVEN, not_tested="An example."),
            "No check Mabillon could set up settles the claim. The claim's page says why. Check "
            "it yourself.",
        ),
        _status(
            _claim(Verdict.UNPROVEN, open_support=1),
            "Unproven for now. Mabillon found records it reads as support, and at least one "
            "waits for you.",
        ),
        _status(
            _claim(Verdict.UNPROVEN, open_contradicts=1),
            "Unproven for now. Mabillon reads a record or check as against the claim. It counts "
            "once you confirm it.",
        ),
        Word(
            STALE[0],
            "Something it rests on changed after it was set. The page says what to do: re-run "
            "the verdicts, or run the full audit.",
        ),
        _status(
            _claim(None),
            "No finished audit covers this claim yet, so it has no verdict.",
        ),
        _status(
            _claim(None, incomplete=True),
            "The audit has not finished this claim. It has no verdict and shows no records "
            "until it does.",
        ),
        Word(
            "(expert override)",
            "The expert's own verdict, in place of the rules' verdict. The report prints it "
            "with the reason.",
        ),
        Word(
            "Verdict confirmed by ...",
            "The examiner's sign-off on the verdict. Expert-confirmed is about the records, not "
            "this sign-off.",
        ),
    ),
    "A verdict is what Mabillon's fixed rules say about one claim. An AI never sets it.",
    open=True,
)

# The report's own legend, but for one sentence it leaves short: code proposes links as well as a
# model labels.
_TIERS_HERE = {
    "inferred": "A reading, not a fact in the file: an AI model's label, or a link that code "
    "proposes from a name.",
}
TIERS = Group(
    "tiers",
    "Where a record comes from",
    tuple(Word(tier, _TIERS_HERE.get(tier, means)) for tier, means in TIER_WORDS),
    "The word beside each record, its provenance tier, says where it comes from and who, if "
    "anyone, accepted it.",
    open=True,
)

ON_A_CLAIM = Group(
    "claim",
    "On a claim",
    (
        Word(
            "claim",
            "One checkable statement from the government's document, such as who sent a message "
            "or when.",
        ),
        Word(
            "¶4.2",
            "A claim's short name: paragraph 4 of the document, the second claim found in it.",
        ),
        Word(
            "part of the claim",
            "One thing that has to be true for the claim to hold. The report calls it an "
            "assumption.",
        ),
        Word("core", "A part the claim cannot be true without."),
        Word(
            "context",
            "Background to the claim. It cannot make the claim Contradicted, but doubt about it "
            "can keep the claim from being Supported.",
        ),
        Word(
            "backed, covered",
            "A part is backed when all its code checks passed, or an expert or counsel accepted "
            "a record that supports it.",
        ),
        Word(
            "Records found",
            "This part is backed. Derived means by code checks alone, confirmed means an expert "
            "accepted a record.",
        ),
        Word(
            "Contradicted by the records",
            "A code check found that the records do not fit this part, and the verdict rests on "
            "that.",
        ),
        Word(
            "Not established",
            "This part is not backed yet. Until every core part is backed, the claim cannot be "
            "Supported.",
        ),
        Word(
            "record",
            "One entry from a phone report, such as a message, a call or a contact.",
        ),
        Word(
            "the model's label",
            "How the AI reads one record against one part of the claim. It is a proposal until a "
            "person accepts or dismisses it.",
        ),
        Word("supports", "The record plainly shows what the part says."),
        Word("contradicts", "The record cannot be true at the same time as the part."),
        Word(
            "complicates",
            "The record bears on the part but leaves it open. It can keep the claim from being "
            "Supported until you dismiss it.",
        ),
        Word("irrelevant", "The record does not bear on the part."),
        Word(
            "Accept",
            "You agree with the label on this record. It counts from the next re-run of the "
            "verdicts or full audit.",
        ),
        Word(
            "Dismiss",
            "You do not agree with the label. The rules then leave the record out.",
        ),
        Word(
            "code check",
            "A fixed test that Mabillon's code runs on the records, such as who sent a message "
            "or when. No AI.",
        ),
        Word(
            "near miss",
            "A record that says nearly what the claim says, or a date in the claim with the wrong "
            "weekday. It decides nothing until an expert says the claim is about it and wrong "
            "about it.",
            also="close, but not the same",
        ),
        Word(
            "inconclusive",
            "The records could not settle this check. It counts neither for the claim nor "
            "against it.",
        ),
        Word(
            "Re-run verdicts",
            "Applies the fixed rules again to the stored records and your decisions. No AI runs. "
            "It is not enough after a change that needs a full audit.",
        ),
        Word(
            "full audit",
            "Runs the searches, checks, AI labels and rules again. Needed after a change to who "
            "used a phone, or a new or changed file, claim, name, account, time zone or event.",
        ),
        Word(
            "AI reviewer",
            "An optional second AI pass that sorts supporting records for you. It is off by "
            "default and decides nothing.",
        ),
        Word(
            "flag",
            "Your note that a label or a verdict looks wrong, or that a record was missed. It "
            "changes no verdict and sends nothing.",
        ),
        Word(
            "rationale withheld",
            "The AI's note on a record used a word Mabillon does not print. Read the record "
            "yourself, then acknowledge it.",
        ),
        Word(
            "Proposed by agent",
            "An AI step suggested what to check for a claim Mabillon could not test. Nothing is "
            "used until you accept.",
        ),
        Word(
            "Other explanations to check",
            "Another way to read the same records that code found, such as someone else using "
            "the phone. Never part of the verdict.",
        ),
        Word(
            "Phone owner, not user",
            "The checks passed, but whose phone it is does not say who used it. The claim stays "
            "Unproven until you accept a supporting record.",
        ),
    ),
)

KINDS = Group(
    "kinds",
    "Kinds of claim",
    (
        Word(
            "communication",
            "A message or call happened, with its people, words, app and time.",
        ),
        Word("identity", "Who used or owns an account, a number or a phone."),
        Word("timing", "When something in the phone's records happened."),
        Word("content meaning", "What the words of a message meant or referred to."),
        Word("count", "How many messages or calls there were."),
        Word("absence", "Something was not found or did not happen."),
        Word("role", "Someone directed, ran, supplied or worked for someone."),
        Word("event", "Something happened off the phone, such as a meeting."),
    ),
)

FILES = Group(
    "files",
    "Files",
    (
        Word(
            "phone report",
            "The file a tool such as Cellebrite or AXIOM exported from a phone.",
        ),
        Word(
            "curated report",
            "Whoever made it chose which records went in. A record missing from it may still be "
            "on the phone.",
        ),
        Word("full extraction", "A copy of everything the tool could read from the phone."),
        Word(
            "cannot show absence",
            "The file may leave records out, so a record missing from it does not show that "
            "something did not happen.",
        ),
        Word(
            "Untested export format",
            "Mabillon has not been tested on this export format or version. Check results "
            "against the source tool.",
        ),
        Word(
            "Import needs review",
            "Mabillon could not read or store part of this file, or its reader for this format "
            "is not yet verified. Open the file's row to see which.",
        ),
        Word(
            "SHA-256, hash",
            "A fingerprint worked out from a file or a log entry. If anything in it changes, the "
            "fingerprint changes too.",
        ),
        Word(
            "row 948",
            "The row's number in the spreadsheet itself, not the number in the report's # column.",
        ),
        Word("Tagged in ...", "A mark that whoever made that report put on a message."),
    ),
)

PEOPLE = Group(
    "people",
    "People and accounts",
    (
        Word(
            "stipulation, stipulated",
            "A fact you set for the case and nobody checked, such as who used each phone. The "
            "report lists it as a limitation. It is not a concession by either side.",
        ),
        Word(
            "examiner, expert",
            "You: the defense examiner whose name is at the top of the page and goes with every "
            "decision.",
        ),
        Word(
            "counsel",
            "The defense lawyer on the case. What counsel accepts is work product, never an "
            "expert's finding.",
        ),
        Word(
            "person",
            "A name in the case: the user you gave a phone, or someone the document names whom "
            "you added.",
        ),
        Word(
            "proposed link",
            "Code suggests that an account is a person's, because a name matches. The checks use "
            "it only after you confirm it.",
        ),
        Word(
            "This phone",
            "The phone's own account or number. It says which phone sent the message, not who "
            "held it.",
        ),
        Word(
            "also called",
            "Another name the document uses for a phone or a person, such as TARGET PHONE. You "
            "enter it.",
        ),
        Word(
            "event the document defines",
            "An event the document names and dates, such as the SEARCH. You enter it so that "
            "claims dated by it can be checked.",
        ),
    ),
)

AI = Group(
    "ai",
    "The AI and the audit",
    (
        Word(
            "the model",
            "The AI that proposes claims and labels records. It never sets a verdict.",
        ),
        Word(
            "On this computer",
            "The AI steps of this case run on this computer. No question from it was sent to the "
            "cloud.",
        ),
        Word(
            "Fast: Opus",
            "The AI steps of this case now run in the cloud, on Claude Opus by Anthropic, one "
            "question at a time.",
        ),
        Word(
            "Cloud AI used",
            f"{SENT} Its next AI step would not go there: the case was moved to this computer, or "
            "the cloud cannot run now. Set up and run says which.",
        ),
        Word(
            "AI key",
            "The code that lets Mabillon use Anthropic's AI. Mabillon gives you one, or your "
            "firm uses its own.",
        ),
        Word(
            "zero data retention",
            "A written agreement that Anthropic keeps no questions or answers after it replies, "
            "with the exceptions listed on Set up and run.",
        ),
        Word(
            "Test run with stand-in components",
            "Some steps of this run used scripted stand-ins, not the real ones. Nothing in it is "
            "a finding.",
        ),
    ),
)

CASE = Group(
    "case",
    "Opening and keeping a case",
    (
        Word(
            "passphrase",
            "What unlocks an encrypted case. Mabillon keeps no copy and cannot recover a lost one.",
            also="password",
        ),
        Word(
            "recovery key",
            "Opens an encrypted case if the passphrase is lost. Mabillon shows it once and keeps "
            "no copy.",
            also="password",
        ),
        Word(
            "encrypted, locked",
            "Nobody can read the case's records and file copies without the passphrase or the "
            "recovery key. The case's name stays readable.",
        ),
        Word(
            "backup",
            "A checked copy of the whole case folder. The copy of a case that is not encrypted "
            "is not encrypted either.",
        ),
    ),
)

LOOK = Group(
    "look",
    "Dates, gaps, quotes and exhibits",
    (
        Word(
            "At the stated time",
            "A record the sentence names is at the stated time or within your tolerance of it. It "
            "does not say who wrote it.",
            also="matches",
        ),
        Word(
            "Not at the stated time",
            "The record the sentence names is outside the stated time by more than your tolerance. "
            "The date may belong to another event in the sentence, so read it yourself.",
            also="differs",
        ),
        Word(
            "Order differs",
            "The document puts a record before or after a stated time, and the record's own time "
            "says otherwise.",
        ),
        Word("Weekday differs", "The weekday the document gives does not match its own date."),
        Word(
            "Order or distance stated",
            "The record is not at the stated time, and the sentence does not say it is: it gives "
            "an order or a distance, such as two weeks later. It is not a finding.",
        ),
        Word(
            "Distance not read",
            "The record is within the stated time, but the sentence also gives a distance or an "
            "order that Mabillon does not read.",
        ),
        Word(
            "Absence not checked",
            "The sentence speaks of records that are absent. Mabillon lists the records it names "
            "and does not check an absence.",
        ),
        Word(
            "Negation not read, Time words not read",
            "The sentence denies something, or says more about time, in words Mabillon does not "
            "read. The row says how far the record is from the stated time, and no more.",
        ),
        Word(
            "Not compared",
            "The document's date could not be read for certain: it reads two ways, such as "
            "3/4/2026, or gives no year. Mabillon does not pick one.",
        ),
        Word(
            "No record tied",
            "The sentence has no quoted words or call number that Mabillon could match to a "
            "timed record, so there was nothing to compare. It is not a finding.",
        ),
        Word(
            "tolerance",
            "How many minutes a record may sit from a stated time and still match. It starts at 5.",
        ),
        Word(
            "gap",
            "A long stretch with no messages or calls on a phone, in an app or in a "
            "conversation. The report calls it a quiet stretch.",
        ),
        Word(
            "pace",
            "The average number of records a day between the first and the last. It is not a "
            "count of missing records.",
        ),
        Word("exchange", "Messages in one conversation with no pause longer than an hour."),
        Word(
            "Not quoted",
            "Mabillon found no quote from the document in this message. The document may still "
            "describe it. It is not a finding.",
        ),
        Word(
            "exhibit",
            "The messages a government exhibit shows, typed in by you so that Mabillon can find "
            "each one in the phone records.",
        ),
        Word(
            "Timeline check, Quiet stretches, Selection audit, Context Restore",
            "The report's names for Timeline, Gaps, Selection and Exhibits, in that order.",
        ),
    ),
)

LOG = Group(
    "log",
    "The record of your work",
    (
        Word(
            "Audit log",
            "The list of every step taken in the case, by Mabillon and by you, in order.",
        ),
        Word(
            "intact",
            "Each entry in the audit log carries the hash of the one before it, and every one "
            "still matches.",
        ),
        Word(
            "Activity",
            "Examiner activity: the claims you opened, when, and for how long. It stays out of "
            "the report unless you include it.",
        ),
        Word(
            "Request letter",
            "A draft asking for the full extractions, for the lawyer to check and send. Mabillon "
            "sends nothing.",
        ),
    ),
)

GROUPS = (VERDICTS, TIERS, ON_A_CLAIM, KINDS, FILES, PEOPLE, AI, CASE, LOOK, LOG)
COUNT = sum(len(g.words) for g in GROUPS)

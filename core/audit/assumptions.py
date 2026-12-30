"""Fixed assumption templates over typed parameters (AssumptionBuilder).

Every assumption Mabillon tests is an instance of one template below. A template fixes the kind,
the claim types it may serve, which AssumptionParams fields it needs and which deterministic
checks can test it. Whoever fills a template (the local model, or the expert in the CLI)
supplies only typed parameters: people, accounts, handles, a phone, a time window with its
zone, an expected count, channels, quoted words. Checks read those parameters, never the
sentence, so a misread "March 20 to 23" cannot turn into a confident pass or fail.

Conventions every template and check shares:
- Parties. Each person_id is one party: the owner accounts of the phone an expert-confirmed
  device_owner stipulation ties to that person, plus accounts an expert linked to them. All
  account_ids and handles together are one more party. A handle counts only if the data
  resolves it to exactly one account (on the one app named in channels, if there is one).
  So "PETROV and @northstar" is person_ids=(PETROV,) plus handles=("@northstar",), and
  "PETROV and REYES" is two person_ids.
- Accounts are matched across phones by app and identifier, never by display name. Handles
  are resolved from the data by the checks, and the detail says how.
- device_ids limits which phones are searched. A count names exactly one phone.
- channels empty means the claim named none, so every channel is searched. 'call' means calls.
- window comes from local_window(): wall-clock bounds in a named zone, resolved to UTC with
  both ends inclusive, as the contract defines. raw keeps the document's own words.
- "After the 10:05 p.m. call" is a window on the later record that starts at 10:05 p.m.
- A new assumption is always tier INFERRED. Nothing here or in a check raises it. rules.py
  decides whether a core assumption is covered, from check results and accepted evidence.
- Proposals that fail validation are dropped, never repaired. A claim left without a usable
  core assumption stays unproven.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ValidationError

from core.audit.channels import named_channels
from core.contracts import (
    Assumption,
    AssumptionKind,
    AssumptionParams,
    Claim,
    ClaimType,
    ProvenanceTier,
    TimeWindow,
    assumption_id,
)

TEMPLATES_VERSION = "1.0.0"

# Fields that name who an assumption is about.
PARTY_FIELDS = ("person_ids", "account_ids", "handles")
_FIELDS = frozenset(AssumptionParams.model_fields)


def local_window(start: datetime, end_exclusive: datetime, tz: str, raw: str) -> TimeWindow:
    """A half-open wall-clock range [start, end_exclusive) in tz, as the contract's TimeWindow.

    "March 20 to 23" is local_window(datetime(2026, 3, 20), datetime(2026, 3, 24), tz, raw).
    The contract's end is inclusive, so it becomes the last microsecond before end_exclusive.
    """
    if start.tzinfo is not None or end_exclusive.tzinfo is not None:
        raise ValueError("give wall-clock times; the zone goes in tz")
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise ValueError(f"unknown time zone {tz!r}") from e
    if end_exclusive <= start:
        raise ValueError("window start must be before its end")
    return TimeWindow(
        start_utc=start.replace(tzinfo=zone).astimezone(UTC),
        end_utc=end_exclusive.replace(tzinfo=zone).astimezone(UTC) - timedelta(microseconds=1),
        tz=tz,
        raw=raw,
    )


def party_count(p: AssumptionParams) -> int:
    """Each person is a party; account_ids and handles together are one more."""
    return len(p.person_ids) + (1 if p.account_ids or p.handles else 0)


# ---------------------------------------------------------------- templates


class Names:
    """How a template's text names phones, people, accounts and counts.

    This base prints Mabillon's own ids ("person:dev:item1:owner", "eq 12"): that is the stored
    Assumption.text, which nothing parses. What a model reads is rendered with
    core.audit.readable.CaseNames instead, so the 14B, the small model and its training data
    see the names the case gives them.
    """

    def person(self, person_id: str) -> str:
        return person_id

    def accounts(self, account_ids: Iterable[str]) -> list[str]:
        return list(account_ids)

    def phone(self, device_id: str) -> str:
        return device_id

    def count(self, op: str, n: int) -> str:
        return f"{op} {n}"


IDS = Names()


@dataclass(frozen=True)
class Template:
    id: str
    kind: AssumptionKind
    claim_types: frozenset[ClaimType]
    checks: tuple[str, ...]  # deterministic checks that test it; () = model stance only
    required: frozenset[str]  # AssumptionParams fields that must be set
    allowed: frozenset[str]  # fields that may be set (required included)
    rule: Callable[[AssumptionParams], str | None]  # extra shape rule; returns the problem
    fmt: Callable[[AssumptionParams, Names], str]

    def render(self, p: AssumptionParams, names: Names | None = None) -> str:
        """The assumption as text; with no names, the stored Assumption.text."""
        return self.fmt(p, names or IDS)

    def problems(self, p: AssumptionParams) -> list[str]:
        out = []
        given = {
            name
            for name in _FIELDS
            if (v := getattr(p, name)) not in (None, (), "") and v is not False  # each_way off
        }
        missing = sorted(self.required - given)
        extra = sorted(given - self.allowed)
        if missing:
            out.append(f"{self.id} needs {', '.join(missing)}")
        if extra:
            out.append(f"{self.id} does not take {', '.join(extra)}")
        if not out and (why := self.rule(p)):
            out.append(f"{self.id}: {why}")
        return out


def _persons(p: AssumptionParams, n: Names) -> str:
    return " and ".join(n.person(x) for x in p.person_ids)


def _who(p: AssumptionParams, n: Names) -> str:
    parts = [n.person(x) for x in p.person_ids]
    if p.account_ids or p.handles:
        parts.append("/".join((*n.accounts(p.account_ids), *p.handles)))
    return " and ".join(parts) or "anyone"


def _when(p: AssumptionParams) -> str:
    return f'"{p.window.raw}" ({p.window.tz})' if p.window else "at any time"


def _on(p: AssumptionParams) -> str:
    return f" on {', '.join(named_channels(p.channels))}" if p.channels else ""


def _lasting(p: AssumptionParams) -> str:
    return f" lasting {p.duration_s[0]} to {p.duration_s[1]} s" if p.duration_s else ""


def _direction(p: AssumptionParams, n: Names) -> str:
    if p.called_by:
        who = [n.person(x) for x in p.called_by if x in p.person_ids]
        return f", counting only calls {' and '.join(who or n.accounts(p.called_by))} placed"
    if p.sent_by:
        who = [n.person(x) for x in p.sent_by if x in p.person_ids]
        return f", counting only messages {' and '.join(who or n.accounts(p.sent_by))} sent"
    return ", with at least one message each way" if p.each_way else ""


def _kinds(p: AssumptionParams) -> str:
    """ "video " for a count or absence of video calls (`call_kinds`), else nothing."""
    return f"{' or '.join(str(k) for k in p.call_kinds)} " if p.call_kinds else ""


def _one_side(names: tuple[str, ...], p: AssumptionParams) -> bool:
    """True when `names` is one side: one person, or exactly the accounts."""
    return (len(names) == 1 and names[0] in p.person_ids) or (
        set(names) == set(p.account_ids) and not set(names) & set(p.person_ids)
    )


def _phones(p: AssumptionParams, n: Names) -> str:
    return ", ".join(n.phone(d) for d in p.device_ids) or "every phone"


def _one_party(p: AssumptionParams) -> str | None:
    return None if party_count(p) == 1 else "name exactly one party (one person, or accounts)"


def _two_parties(p: AssumptionParams) -> str | None:
    return None if party_count(p) == 2 else "name exactly two parties"


def _time_rule(p: AssumptionParams) -> str | None:
    if p.quoted_text:
        return "a duration only applies to calls" if p.duration_s else None
    if "call" not in p.channels:
        return "pick a message by its quoted text, or a call by its parties with channel 'call'"
    return None if party_count(p) >= 1 else "a call is picked by its parties; name at least one"


def _count_rule(p: AssumptionParams) -> str | None:
    if len(p.device_ids) != 1:
        return "a count is about one phone; name exactly one device"
    if (p.sent_by or p.each_way) and "call" in {c.strip().lower() for c in p.channels}:
        return "a count of calls reads no direction; sent_by and each_way are for messages"
    if p.sent_by and not (
        (len(p.sent_by) == 1 and p.sent_by[0] in p.person_ids)
        or (set(p.sent_by) == set(p.account_ids) and not set(p.sent_by) & set(p.person_ids))
    ):
        return "sent_by names one side: one person, or exactly the accounts"
    if p.called_by and not _one_side(p.called_by, p):
        return "called_by names one side: one person, or exactly the accounts"
    return _two_parties(p)


def _absence_rule(p: AssumptionParams) -> str | None:
    if (p.called_by or p.call_kinds) and {c.strip().lower() for c in p.channels} != {CALL_WORD}:
        return "called_by and call_kinds are read only for an absence of calls alone"
    if p.called_by and not _one_side(p.called_by, p):
        return "called_by names one side: one person, or exactly the accounts"
    return _two_parties(p)


def _caller_rule(p: AssumptionParams) -> str | None:
    if CALL_WORD not in {c.strip().lower() for c in p.channels}:
        return "a caller is read from the call log; channels must hold 'call'"
    if not (
        (len(p.sent_by) == 1 and p.sent_by[0] in p.person_ids)
        or (
            set(p.sent_by) == set(p.account_ids)
            and not set(p.sent_by) & set(p.person_ids)
            and not p.handles
        )
    ):
        return "sent_by names the side that placed the call: one person, or exactly the accounts"
    return _two_parties(p)


def _caller(p: AssumptionParams, n: Names) -> str:
    if len(p.sent_by) == 1 and p.sent_by[0] in p.person_ids:
        return n.person(p.sent_by[0])
    return "/".join(n.accounts(p.sent_by))


def _same_account_rule(p: AssumptionParams) -> str | None:
    if len(p.handles) < 2:
        return "name at least two handles"
    return None if len(p.channels) == 1 else "name the one app the handles are on"


def _contact_rule(p: AssumptionParams) -> str | None:
    if len(p.device_ids) != 1 or len(p.account_ids) + len(p.handles) != 1:
        return (
            "name one device and either the one account that holds the number or, as a handle,"
            " the one number or e-mail address the claim writes"
        )
    return None


def _saved_as(p: AssumptionParams, n: Names) -> str:
    if p.handles:
        return f"with the {'e-mail address' if '@' in p.handles[0] else 'number'} {p.handles[0]}"
    return f"with the number of {n.accounts(p.account_ids[:1])[0]}"


def _none(_: AssumptionParams) -> str | None:
    return None


_ALL = frozenset(ClaimType)
CALL_WORD = "call"  # the channel that means the call log
_FREE = _FIELDS - {
    "expected_count",
    "count_op",
    "duration_s",
    "sent_by",
    "each_way",
    "called_by",
    "call_kinds",
}

TEMPLATES: dict[str, Template] = {
    t.id: t
    for t in [
        Template(
            "sender",
            AssumptionKind.IDENTITY,
            _ALL,
            ("sender",),
            frozenset({"quoted_text"}),
            frozenset({"quoted_text", "channels", "device_ids", *PARTY_FIELDS}),
            _one_party,
            lambda p, n: f'The message "{p.quoted_text}" was sent by {_who(p, n)}{_on(p)}',
        ),
        Template(
            "record_time",
            AssumptionKind.TIME,
            _ALL,
            ("time",),
            frozenset({"window"}),
            frozenset(
                {"window", "quoted_text", "duration_s", "channels", "device_ids", *PARTY_FIELDS}
            ),
            _time_rule,
            lambda p, n: (
                f'The message "{p.quoted_text}" ({_who(p, n)}) was sent {_when(p)}'
                if p.quoted_text
                else f"A call between {_who(p, n)}{_lasting(p)} happened {_when(p)}"
            ),
        ),
        Template(
            # Who placed one call: code fills it from a claim's plain words ("X placed a call
            # to Y", "X received a call from Y"), never the model. sent_by is the calling side.
            # The caller check reads the call log's direction on the phone that holds it.
            "caller",
            AssumptionKind.IDENTITY,
            _ALL,
            ("caller",),
            frozenset({"window", "channels", "sent_by"}),
            frozenset({"window", "channels", "sent_by", "device_ids", "duration_s", *PARTY_FIELDS}),
            _caller_rule,
            lambda p, n: (
                f"{_caller(p, n)} placed the call between {_who(p, n)}{_lasting(p)}{_on(p)} "
                f"{_when(p)}"
            ),
        ),
        Template(
            "message_count",
            AssumptionKind.COMPLETENESS,
            frozenset({ClaimType.COUNT, ClaimType.COMMUNICATION}),
            ("count",),
            frozenset({"window", "expected_count", "count_op", "device_ids"}),
            frozenset(
                {
                    "window",
                    "expected_count",
                    "count_op",
                    "device_ids",
                    "channels",
                    "sent_by",
                    "each_way",
                    "called_by",
                    "call_kinds",
                    *PARTY_FIELDS,
                }
            ),
            _count_rule,
            lambda p, n: (
                f"{_phones(p, n)} holds {n.count(p.count_op or '', p.expected_count or 0)} "
                f"{_kinds(p) + 'calls' if 'call' in p.channels else 'messages'} between "
                f"{_who(p, n)}{_on(p)} {_when(p)}{_direction(p, n)}"
            ),
        ),
        Template(
            "no_contact",
            AssumptionKind.COMPLETENESS,
            frozenset({ClaimType.ABSENCE, ClaimType.TIMING, ClaimType.EVENT}),
            ("absence",),
            frozenset({"window"}),
            frozenset(
                {"window", "channels", "device_ids", "called_by", "call_kinds", *PARTY_FIELDS}
            ),
            _absence_rule,
            lambda p, n: (
                f"No {_kinds(p) + 'calls' if p.call_kinds else 'contact'} between {_who(p, n)}"
                f"{_on(p)} {_when(p)} on {_phones(p, n)}{_direction(p, n)}"
            ),
        ),
        Template(
            "same_account",
            AssumptionKind.IDENTITY,
            frozenset({ClaimType.IDENTITY, ClaimType.TIMING, ClaimType.COUNT}),
            ("same_account",),
            frozenset({"channels", "handles"}),
            frozenset({"channels", "handles", "device_ids"}),
            _same_account_rule,
            lambda p, n: f"On {', '.join(p.channels)}, {', '.join(p.handles)} are one account",
        ),
        Template(
            "contact_entry",
            AssumptionKind.IDENTITY,
            _ALL,
            ("contact",),
            frozenset({"device_ids", "quoted_text"}),
            frozenset({"device_ids", "quoted_text", "account_ids", "handles"}),
            _contact_rule,
            lambda p, n: f'{_phones(p, n)} has a contact "{p.quoted_text}" {_saved_as(p, n)}',
        ),
        Template(
            "weekday_date",
            AssumptionKind.TIME,
            _ALL,
            ("weekday",),
            frozenset({"quoted_text", "window"}),
            frozenset({"quoted_text", "window", "channels", "device_ids", *PARTY_FIELDS}),
            _none,
            lambda p, n: f'The weekday in "{p.quoted_text}" means {_when(p)}',
        ),
        Template(
            "meaning",
            AssumptionKind.MEANING,
            _ALL,
            (),
            frozenset({"quoted_text"}),
            _FREE,
            _none,
            lambda p, n: f'The words "{p.quoted_text}" mean what the claim says they mean',
        ),
        Template(
            "authorship",
            AssumptionKind.IDENTITY,
            _ALL,
            (),
            frozenset({"person_ids", "account_ids"}),
            _FREE,
            _none,
            lambda p, n: (
                f"{_persons(p, n)} personally wrote what {'/'.join(n.accounts(p.account_ids))} sent"
            ),
        ),
        Template(
            "person_identity",
            AssumptionKind.IDENTITY,
            _ALL,
            (),
            frozenset({"person_ids"}),
            _FREE,
            _none,
            lambda p, n: (
                f"{'/'.join(n.accounts(p.account_ids)) or ', '.join(p.handles) or 'The account'}"
                f" belongs to {_persons(p, n)}"
            ),
        ),
        Template(
            "role",
            AssumptionKind.EVENT,
            frozenset({ClaimType.ROLE, ClaimType.EVENT}),
            (),
            frozenset({"person_ids"}),
            _FREE,
            _none,
            lambda p, n: f"{_persons(p, n)} played the role the claim states",
        ),
        Template(
            "event",
            AssumptionKind.EVENT,
            _ALL,
            (),
            frozenset(),
            _FREE,
            _none,
            lambda p, n: f"The event the claim states happened, involving {_who(p, n)} {_when(p)}",
        ),
        Template(
            "claim_date",
            AssumptionKind.TIME,
            _ALL,
            ("claim_weekday",),
            frozenset({"window"}),
            frozenset({"window"}),
            _none,
            lambda p, n: f'The date "{p.window.raw if p.window else ""}" is right as written',
        ),
    ]
}


# Templates only code fills, from the claim's own words: no model is offered them (the filler's
# and the testability step's prompts and answer schemas leave them out), and a model's answer
# naming one is refused.
CODE_ONLY_TEMPLATES = frozenset({"caller", "claim_date"})
# Templates about the claim's own words alone: no record can bear on them, so none is retrieved
# for them or sent to a model.
CLAIM_ONLY_TEMPLATES = frozenset({"claim_date"})


def asks_the_records(assumptions: Iterable[Assumption]) -> bool:
    """True when some core assumption asks something of the records. A claim with none is not
    tested, whatever the calendar says of the date it writes."""
    return any(a.is_core and a.template_id not in CLAIM_ONLY_TEMPLATES for a in assumptions)


# ---------------------------------------------------------------- building assumptions


def parse_params(
    template_id: str, params: Mapping[str, Any] | AssumptionParams
) -> AssumptionParams:
    """Validate parameters against the contract and the template. Raises ValueError."""
    template = TEMPLATES.get(template_id)
    if template is None:
        raise ValueError(f"unknown template {template_id!r}")
    parsed = (
        params
        if isinstance(params, AssumptionParams)
        else AssumptionParams.model_validate(dict(params))
    )
    problems = template.problems(parsed)
    if problems:
        raise ValueError("; ".join(problems))
    return parsed


def instantiate(
    claim_id: str,
    template_id: str,
    params: Mapping[str, Any] | AssumptionParams,
    is_core: bool = True,
) -> Assumption:
    """One assumption from a template. Always tier INFERRED; the id is content-derived."""
    template = TEMPLATES[template_id]
    parsed = parse_params(template_id, params)
    return Assumption(
        id=assumption_id(claim_id, template_id, parsed),
        claim_id=claim_id,
        kind=template.kind,
        template_id=template_id,
        template_version=TEMPLATES_VERSION,
        params=parsed,
        text=template.render(parsed),
        is_core=is_core,
        tier=ProvenanceTier.INFERRED,
    )


def template_of(assumption: Assumption) -> Template | None:
    """The template an assumption was built from, or None if it is unknown or its parameters
    no longer fit (a check then reports that instead of guessing from the text)."""
    template = TEMPLATES.get(assumption.template_id)
    if template is None or template.problems(assumption.params):
        return None
    return template


# The words a code-made assumption's text ends with, so the expert who accepts it, the report
# and the eval all see that code filled it, not the model (validation fill g).
CODE_MADE_NOTE = " Filled from the claim's wording."


# The words code puts before CODE_MADE_NOTE on the event it adds for a claim's words no check
# reads (filler 12, `LocalAssumptionFiller._add_unread_event`), so the expert sees why it is
# there and the testability sheet check tells it from a model's event whose range code repaired
# (CodeRabbit on #265).
UNREAD_EVENT_NOTE = " Added because the claim states more than its checks read."


# Said before that note where the claim calls a message a reply (filler 45, `whole_claim.replies`).
NO_EARLIER_MESSAGE = (
    " The claim calls the message a reply, and the records hold no message from the other side in "
    "that conversation in the 24 hours before it."
)


def is_unread_event(template_id: str, text: str) -> bool:
    """True when an assumption is the event code adds for words no check reads."""
    return template_id == "event" and text.endswith(UNREAD_EVENT_NOTE + CODE_MADE_NOTE)


def is_code_made(text: str) -> bool:
    """True when an assumption's text says code filled it from the claim's wording."""
    return text.endswith(CODE_MADE_NOTE)


@dataclass(frozen=True)
class Proposal:
    """One filled template, as proposed by the local model or typed by the expert.
    `code_made`: code filled it, or some of its parameters, from the claim's own words.
    `unread`: code added it, whole, for words no check reads (an event; implies code_made).
    `why`: what its text says of that before the note (`NO_EARLIER_MESSAGE`)."""

    template_id: str
    params: Mapping[str, Any] | AssumptionParams
    is_core: bool = True
    code_made: bool = False
    unread: bool = False
    why: str = ""


def from_proposal(claim_id: str, proposal: Proposal) -> Assumption:
    """The assumption a proposal fills, its text ending with CODE_MADE_NOTE when code filled
    it: every path that builds one from a proposal (the builder, the testability step's repair)
    keeps the note. Raises as `instantiate` does."""
    a = instantiate(claim_id, proposal.template_id, proposal.params, proposal.is_core)
    if proposal.unread:
        a = a.model_copy(
            update={"text": a.text + proposal.why + UNREAD_EVENT_NOTE + CODE_MADE_NOTE}
        )
    elif proposal.code_made:
        a = a.model_copy(update={"text": a.text + CODE_MADE_NOTE})
    return a


@dataclass(frozen=True)
class Rejected:
    proposal: Proposal
    reason: str


type Filler = Callable[[Claim, list[Template]], Iterable[Proposal]]


def templates_for(claim_type: ClaimType) -> list[Template]:
    return [t for t in TEMPLATES.values() if claim_type in t.claim_types]


class TemplateAssumptionBuilder:
    """AssumptionBuilder. The filler proposes; this class validates and fails closed.

    Proposals naming an unknown template, a template not allowed for the claim type, or
    parameters that do not validate are dropped and kept in `rejected` for the run log.
    A duplicate (same template and parameters) is kept once.
    """

    def __init__(self, filler: Filler) -> None:
        self._filler = filler
        self.rejected: list[Rejected] = []
        self._why: dict[str, list[str]] = {}  # claim id -> what was refused, last build
        self._records: dict[str, list[str]] = {}  # claim id -> the records code named in it

    def build(self, claim: Claim) -> list[Assumption]:
        allowed = templates_for(claim.claim_type)
        allowed_ids = {t.id for t in allowed}
        out: dict[str, Assumption] = {}
        why: list[str] = []
        for proposal in self._filler(claim, allowed):
            if proposal.template_id not in allowed_ids:
                reason = f"template {proposal.template_id!r} is not allowed for {claim.claim_type}"
                self.rejected.append(Rejected(proposal, reason))
                why.append(reason)
                continue
            try:
                a = from_proposal(claim.id, proposal)
            except (ValidationError, ValueError) as e:
                self.rejected.append(Rejected(proposal, str(e)))
                why.append(f"template {proposal.template_id!r}: {e}")
                continue
            out.setdefault(a.id, a)
        drops = getattr(self._filler, "drops", None)  # the local-model filler keeps its refusals
        kept = drops if isinstance(drops, list) else []
        mine = [d for d in kept if getattr(d, "claim_id", None) == claim.id]
        self._why[claim.id] = [d.reason for d in mine] + why
        self._records[claim.id] = [i for d in mine for i in getattr(d, "records", ())]
        return list(out.values())

    def refused(self, claim_id: str) -> list[str]:
        """Why proposals for the claim were refused in its last build, model and code
        refusals alike, in order. Empty when nothing was proposed or nothing was refused."""
        return list(self._why.get(claim_id, ()))

    def named_records(self, claim_id: str) -> list[str]:
        """The calls and messages those refusals name, as the code that wrote them gave them:
        never read out of a refusal's words, which may repeat the model's answer."""
        return list(self._records.get(claim_id, ()))


def _no_proposals(claim: Claim, allowed: list[Template]) -> list[Proposal]:
    return []


def create(conn: sqlite3.Connection, filler: Filler | None = None) -> TemplateAssumptionBuilder:
    """Pipeline hook: the AssumptionBuilder.

    The filler (the local model, or the expert's entries) is passed in. With none, no
    assumptions are proposed, so every claim stays unproven: the safe default, never a guess.
    """
    return TemplateAssumptionBuilder(filler or _no_proposals)

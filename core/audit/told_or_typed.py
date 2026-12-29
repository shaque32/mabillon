"""Words a claim says one party told the other: typed, or said aloud on a call?

"On June 2, 2026, REYES told DIAZ, (quote)" names no message and no app. The checks find the
words in a message of June 9 and would contradict the claim. But the words may have been said on
a call of June 2, and no record shows what is said on a call. So (the overseer's rule,
2026-12-26): when a check of the typed words fails such a claim, and the log holds a call in the
claimed time that is or may be between the parties, the claim is not tested and stays unproven.
With no such call the check's answer stands, as it does when the claim says the words were typed.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable, Iterator
from datetime import timedelta
from itertools import permutations

from core.audit import about_a_day, plain_sentence
from core.audit.assumptions import Proposal, from_proposal, party_count
from core.audit.checks import run_checks
from core.audit.checks._common import (
    CaseData,
    Row,
    call_devices,
    calls_for_accounts,
    other_forms,
    parties,
    tied_people,
)
from core.contracts import Assumption, AssumptionParams, CheckOutcome, TimeWindow

# The words that say a quote was typed: kinds of `plain_sentence`, and the verbs it holds in one
# kind with "asked" and "replied", which may be said aloud.
_TYPED_KINDS = frozenset({"app", "message", "chat", "sent", "send"})
_TYPED_VERBS_RE = re.compile(
    r"\b(?:wrote|written|writing|texted|messaged|e-?mailed|posted)\b", re.IGNORECASE
)
_NAMED_CALLS = 3  # calls the reason names one by one


def names_a_message(text: str) -> bool:
    """True when a claim, its quotes blanked, says the words were typed: a word for a message
    or a chat, an app, or a verb of writing or sending. "Told", "asked" and "said" do not."""
    kinds = {t.kind for t in plain_sentence.tokens(text, (0, 0, ""))}
    return bool(kinds & _TYPED_KINDS) or _TYPED_VERBS_RE.search(text) is not None


def maybe_spoken(
    claim_id: str,
    text: str,
    proposals: Iterable[Proposal],
    data: CaseData,
    conn: sqlite3.Connection,
) -> str | None:
    """Why typed messages do not settle the claim (`text`, its quotes blanked), or None when they
    do, when no call may hold the words, or when the claim says the words were typed."""
    if names_a_message(text):
        return None
    quoted = [a for a in _built(claim_id, proposals) if a.is_core and a.params.quoted_text]
    times = [a for a in quoted if a.params.window is not None and not a.params.channels]
    if not times or not any(
        r.outcome is CheckOutcome.FAIL for a in quoted for r in run_checks(a, conn)
    ):
        return None
    for a in times:
        # "REYES said, (quote)": the time row may name nobody, and the sender row names REYES
        who = next((x.params for x in (a, *quoted) if party_count(x.params)), None)
        if who is None or a.params.window is None:
            continue
        if calls := _calls(data, who, a.params.window):
            more = len(calls) - _NAMED_CALLS
            named = ", ".join(calls[:_NAMED_CALLS]) + (f" and {more} more" if more > 0 else "")
            return (
                "the claim does not say the words were typed, no message settles it, and they may"
                f" have been said on a call the log holds in that time ({named})"
            )
    return None


def _built(claim_id: str, proposals: Iterable[Proposal]) -> Iterator[Assumption]:
    for p in proposals:
        try:
            yield from_proposal(claim_id, p)
        except ValueError:  # the builder refuses it too, with its own reason
            continue


def _calls(data: CaseData, p: AssumptionParams, window: TimeWindow) -> list[str]:
    """The calls in the time range that are, or may be, between two of the parties: each side the
    row gives is a party's account, or one that may write the same phone number on another app. A
    blank side may be anyone, but not on a phone that is only a third person's. With one party
    named, any call of theirs, whoever's phone holds it. A row that names nobody shows no call of
    theirs (Android logs hold many), so it does not count. A call under way in the range counts,
    and one with no usable time."""
    found = parties(data, p)
    if not found:
        return []
    sides = [data.account_ids(x.keys) | other_forms(data, x.keys) for x in found]
    people: list[str | None] = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
    sources = set(data.sources_for(p.device_ids))
    rows = [r for r in calls_for_accounts(data, set().union(*sides)) if r.source_id in sources]
    if about_a_day.words(window.raw):
        window = about_a_day.reach(window)
    rows = [r for r in rows if _under_way(r, window)]
    devices = call_devices(data, [r.id for r in rows])
    ties = tied_people(data)

    def a_third_persons(device_id: str | None) -> bool:
        """True for a phone confirmed facts tie to people, none of them a party."""
        if device_id is None or None in people:
            return False
        own = [ties.get(x.key, set()) for x in data.accounts.values() if x.device_id == device_id]
        owners = set().union(
            *own, *({q} for _, d, q, s in data.stipulations if (d, s) == (device_id, "confirmed"))
        )
        return bool(owners) and not owners & set(people)

    def theirs(r: Row) -> bool:
        if len(sides) == 1:
            return True
        ends = [{r.sender} if r.sender else set(), set(r.recipients)]
        if not all(ends) and a_third_persons(devices.get(r.id)):
            return False
        # "told DIAZ and ORLOV": a call between any two of them
        return any(
            all(not end or end & s for end, s in zip(ends, two, strict=True))
            for two in permutations(sides, 2)
        )

    return list(dict.fromkeys(r.id for r in rows if theirs(r)))


def _under_way(r: Row, window: TimeWindow) -> bool:
    if r.ts_utc is None:
        return True
    ended = r.ts_utc + timedelta(seconds=r.duration_s or 0)
    return r.ts_utc <= window.end_utc and ended >= window.start_utc


__all__ = ("maybe_spoken", "names_a_message")

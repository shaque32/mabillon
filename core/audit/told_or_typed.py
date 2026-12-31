"""Words a claim says one party told the other: typed, or said aloud on a call?

"On June 2, 2026, REYES told DIAZ, (quote)" names no message and no app. The checks find the
words in a message of June 9 and would contradict the claim. But the words may have been said on
a call of June 2, and no record shows what is said on a call. So (the overseer's rule,
2026-12-26): when a check of the typed words fails such a claim, and the log holds a call in the
claimed time that is or may be between the parties, the claim is not tested and stays unproven.
With no such call the check's answer stands, as it does when the claim says the words were typed.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Iterator
from datetime import datetime
from itertools import permutations
from typing import NamedTuple

from core.audit import about_a_day, plain_sentence
from core.audit.assumptions import Proposal, from_proposal, party_count
from core.audit.checks import run_checks
from core.audit.checks._common import (
    CaseData,
    Row,
    _is_emoji,
    call_devices,
    calls_for_accounts,
    calls_with_no_side,
    other_forms,
    parties,
    tied_people,
)
from core.audit.checks.caller import LONGEST_S
from core.contracts import Assumption, AssumptionParams, CheckOutcome, TimeWindow

# The words that say a quote was typed: kinds of `plain_sentence`, and the verbs it holds in one
# kind with "asked" and "replied", which may be said aloud.
_TYPED_KINDS = frozenset({"app", "message", "chat", "sent", "send"})
_TYPED_VERBS_RE = re.compile(
    r"\b(?:wrote|written|writing|texted|messaged|e-?mailed|posted)\b", re.IGNORECASE
)
# what may stand before "call": "a Signal group call", "a WhatsApp voice call"
_BESIDE_CALL = frozenset({"app", "chat", "kind", "way", "phone"})
# spoken: "in a video chat", "in a voice message", "on FaceTime", "by phone, on Signal"
_SPOKEN_RE = re.compile(
    r"\b(?:(?:video|voice|audio)[\s-]*(?P<a>group\s+)?(?:chat|message|note|memo)s?"
    r"|(?:tele)?phone[\s-]*(?P<b>group\s+)?chats?|facetime|zoom)\b"
    r"|\b(?:by|over\s+the)\s+(?:tele)?phone(?=\s*,|\s+(?:on|over|via|using)\b)",
    re.IGNORECASE,
)
# "REYES called or texted DIAZ, (quote)"
_CALLED_OR_TYPED_RE = re.compile(
    r"\b(?:(?:tele)?phoned|called)\s+or\s+(?:texted|messaged|wrote)\b"
    r"|\b(?:texted|messaged|wrote)\s+or\s+(?:(?:tele)?phoned|called)\b",
    re.IGNORECASE,
)
# a row holds one account on each side, and such a call may have had more people on it
_GROUP_CALL_RE = re.compile(
    r"\b(?:group|conference|multi-?party|(?:three|3)-way)(?:\s+\w+){0,2}\s+calls?\b", re.IGNORECASE
)
_WHERE = frozenset({"on", "in", "via", "using", "by", "over", "comma", "the", "a"})
_NAMED = 3  # calls and messages the reason names one by one
# how the reason opens; `pipeline.not_tested_reason` knows it by this, for records were searched
SPOKEN = "the words may have been said on a call"


def _as_calls(text: str) -> str:
    """The text with "phone chat", "video group chat" and the like as "call" or "group call"."""
    return _SPOKEN_RE.sub(lambda m: "group call" if m["a"] or m["b"] else "call", text)


def _either_way(kinds: list[str]) -> bool:
    """ "By call or text", "by text or by phone", "in calls and messages": the claim does not say
    which. "By text or phone message" says typed."""
    for i, kind in enumerate(kinds):
        spoken = {"call", "calls", "phone"} if kind == "or" else {"call", "calls"}
        if kind not in ("or", "and") or i == 0:
            continue
        left, right = kinds[i - 1], [k for k in kinds[i + 1 :] if k not in _WHERE][:2]
        if right[:1] == ["phone"] and right[1:] in (["call"], ["calls"]):
            right = right[1:]
        elif right[:1] == ["phone"] and right[1:] and right[1] in _TYPED_KINDS:
            continue
        for one, other in ((left, right[:1]), (right[0] if right else "", [left])):
            if one in spoken and other and other[0] in _TYPED_KINDS:
                return True
    return False


def names_a_message(text: str) -> bool:
    """True when a claim, its quotes blanked, says the words were typed: a word for a message
    or a chat, an app, or a verb of writing or sending. "Told", "asked" and "said" do not, and
    neither does the app of a call ("on a Signal call", "on a group call")."""
    text = _as_calls(text)
    kinds = [t.kind for t in plain_sentence.tokens(text, (0, 0, ""))]
    if _either_way(kinds) or _CALLED_OR_TYPED_RE.search(text):
        return False
    for i, kind in enumerate(kinds):
        before = next((k for k in reversed(kinds[:i]) if k not in _WHERE), None)
        if kind == "app" and before in ("call", "calls"):
            continue  # "in a voice call, on Signal"
        after = next((k for k in kinds[i + 1 :] if k not in _BESIDE_CALL), None)
        if kind in _TYPED_KINDS and not (kind in _BESIDE_CALL and after in ("call", "calls")):
            return True
    if "received" in kinds and not {"call", "calls"} & set(kinds):
        return True  # "DIAZ received (quote) from REYES"
    return _TYPED_VERBS_RE.search(text) is not None


class Spoken(NamedTuple):
    """Why a claim is left open, and the calls and messages that reason names."""

    reason: str
    records: tuple[str, ...]


def maybe_spoken(
    claim_id: str,
    text: str,
    proposals: Iterable[Proposal],
    data: CaseData,
    conn: sqlite3.Connection,
) -> Spoken | None:
    """Why typed messages do not settle the claim (`text`, its quotes blanked), or None when they
    do, when no call may hold the words, or when the claim says the words were typed."""
    if names_a_message(text):
        return None
    core = [a for a in _built(claim_id, proposals) if a.is_core]
    quoted = [a for a in core if a.params.quoted_text]
    if any(_is_emoji(ch) and ch > "\u2190" for a in quoted for ch in a.params.quoted_text or ""):
        return None  # nobody says one aloud (an accent, a degree or a trade mark sign is no emoji)
    # when the words were said, or the call they were said on ("on a call, REYES told DIAZ"). Not
    # the day "Monday" in the quote means (weekday_date)
    times = [a for a in core if a.template_id in ("record_time", "caller")]
    if not times:
        return None
    failed = [r for a in quoted for r in run_checks(a, conn) if r.outcome is CheckOutcome.FAIL]
    if not failed:
        return None
    speaker = next((a.params for a in quoted if a.template_id == "sender"), None)
    group = _GROUP_CALL_RE.search(_as_calls(text)) is not None
    for a in times:
        # "REYES said, (quote)": the time row may name nobody, and the sender row names REYES
        who = next((x.params for x in (a, *quoted) if party_count(x.params)), None)
        if who is None or a.params.window is None:
            continue
        if calls := _calls(data, who, a.params.window, speaker, group):
            typed = list(dict.fromkeys(i for r in failed for i in r.record_ids))
            found = f" ({_some(typed)})" if typed else ""
            return Spoken(
                f"{SPOKEN} the log holds that was, or may have been, in that time"
                f" ({_some(calls)}), and the typed words found{found} do not fit the claim",
                (*calls[:_NAMED], *typed[:_NAMED]),
            )
    return None


def _some(ids: list[str]) -> str:
    more = len(ids) - _NAMED
    return ", ".join(ids[:_NAMED]) + (f" and {more} more" if more > 0 else "")


def _built(claim_id: str, proposals: Iterable[Proposal]) -> Iterator[Assumption]:
    for p in proposals:
        try:
            yield from_proposal(claim_id, p)
        except ValueError:  # the builder refuses it too, with its own reason
            continue


def _calls(
    data: CaseData,
    p: AssumptionParams,
    window: TimeWindow,
    speaker: AssumptionParams | None,
    group: bool,
) -> list[str]:
    """The calls in the time range that are, or may be, between two of the parties, one of them the
    speaker (the claim's sender row) where it names one: each side the row gives is a party's
    account, or one that may write the same phone number on another app, or one the case gives a
    name the claim writes (`Party.also`). A call whose import lists
    both counts too (`_listed`). A blank side may be anyone, but not on a phone that is only a
    third person's, and a row that names nobody shows no call between two parties (Android logs
    hold many). With one party in all, any call of theirs, whoever's phone holds it, and any call
    on their own phone. On a `group` call, any call of any of them, and one that names nobody. A
    call under way in the range counts, and one with no usable time."""

    def accounts(q: AssumptionParams) -> list[set[str]]:
        return [
            data.account_ids(x.keys | x.also.keys()) | other_forms(data, x.keys)
            for x in parties(data, q)
        ]

    sides = accounts(p)
    if not sides:
        return []
    said = set().union(*accounts(speaker)) if speaker is not None else set()
    people = set(p.person_ids)
    named = not (p.account_ids or p.handles)  # every party is a person
    if speaker is not None and said and not any(s & said for s in sides):
        sides.append(said)  # the time row names the listeners alone
        people |= set(speaker.person_ids)
        named = named and not (speaker.account_ids or speaker.handles)
    sources = set(data.sources_for(p.device_ids))
    if about_a_day.words(window.raw):
        window = about_a_day.reach(window)
    rows = [r for r in calls_for_accounts(data, set().union(*sides)) if r.source_id in sources]
    rows = _held(data, rows, window)
    owners = _phone_people(data)
    if len(sides) == 1:
        own = {d for d, who in owners.items() if who & people}
        own |= {x.device_id for x in data.accounts.values() if x.id in sides[0] and x.device_id}
        rows += _listed(data, [(sides[0], None)], sources, window)
        return list(dict.fromkeys([*(r.id for r in rows), *_on_own(data, own, sources, window)]))
    if group:
        # an importer may store a call of many people with nobody on either side
        pids = [*people, *([] if named else [None])]
        blank = calls_with_no_side(data, sources, p.device_ids, pids)
        rows += _held(data, blank, window)
        rows += _listed(data, [(s, None) for s in sides], sources, window)
        return list(dict.fromkeys(r.id for r in rows))
    # "REYES told DIAZ and ORLOV": a call of REYES with either, not one between the two of them
    pairs = [two for two in permutations(sides, 2) if not said or (two[0] | two[1]) & said]
    devices = call_devices(data, [r.id for r in rows])

    def theirs(r: Row) -> bool:
        ends = [{r.sender} if r.sender else set(), set(r.recipients)]
        holders = owners.get(devices.get(r.id) or "", set())
        if not all(ends) and named and holders and not holders & people:
            return False  # the blank side is the third person whose phone it is
        return any(
            all(not end or end & s for end, s in zip(ends, two, strict=True)) for two in pairs
        )

    found = [r for r in rows if theirs(r)] + _listed(data, pairs, sources, window)
    return list(dict.fromkeys(r.id for r in found))


def _listed(
    data: CaseData,
    pairs: list[tuple[set[str], set[str] | None]],
    sources: set[str],
    window: TimeWindow,
) -> list[Row]:
    """The calls in the range whose record names both of a pair, by two accounts, though the call
    stores the first of several people, or no side at all: the import lists everyone. With one
    party in all, a call that names them."""
    named = {i: a | b for i, (a, b) in data.several_on_a_side.items()} | data.named_with_no_side
    ids = {
        i
        for i, who in named.items()
        for a, b in pairs
        if who & a and (b is None or (who & b and len(who & (a | b)) > 1))
    }
    if not ids:
        return []
    rows = [
        *calls_for_accounts(data, set().union(*named.values())),
        *calls_with_no_side(data, sources),
    ]
    return _held(data, [r for r in rows if r.id in ids and r.source_id in sources], window)


def _phone_people(data: CaseData) -> dict[str, set[str]]:
    """Each phone's people by confirmed facts: its confirmed owner, and whoever a confirmed link
    ties to one of its own accounts."""
    out: dict[str, set[str]] = {}
    for _, device_id, person, status in data.stipulations:
        if status == "confirmed":
            out.setdefault(device_id, set()).add(person)
    ties = tied_people(data)
    for x in data.accounts.values():
        if x.device_id is not None:
            out.setdefault(x.device_id, set()).update(ties.get(x.key, set()))
    return out


def _held(data: CaseData, rows: list[Row], window: TimeWindow) -> list[Row]:
    """The calls that may have been under way in the range. One the log marks as missed, with no
    length, was over as soon as it rang."""
    rows = [r for r in rows if _under_way(r.ts_utc, r.duration_s, window)]
    missed = {
        cid
        for (cid,) in data.conn.execute(
            "SELECT id FROM calls WHERE direction = 'missed' AND duration_s IS NULL"
            " AND id IN (SELECT value FROM json_each(?))",
            (json.dumps([r.id for r in rows]),),
        )
    }
    return [r for r in rows if r.id not in missed or _under_way(r.ts_utc, 0, window)]


def _on_own(data: CaseData, own: set[str], sources: set[str], window: TimeWindow) -> list[str]:
    """The calls on the one named party's own phones that leave a side blank: many logs do not
    write the phone's own side, and a call on that phone is a call of theirs."""
    rows = data.conn.execute(
        "SELECT id, source_id, ts_utc, CASE WHEN direction = 'missed' THEN ifnull(duration_s, 0)"
        " ELSE duration_s END FROM calls"
        " WHERE (from_account_id IS NULL OR to_account_id IS NULL)"
        " AND device_id IN (SELECT value FROM json_each(?))"
        " AND source_id IN (SELECT value FROM json_each(?)) ORDER BY id",
        (json.dumps(sorted(own)), json.dumps(sorted(sources))),
    )
    return [cid for cid, sid, ts, dur in rows if _under_way(data.time(sid, ts), dur, window)]


def _under_way(ts: datetime | None, duration_s: int | None, window: TimeWindow) -> bool:
    """True for a call that may have been under way in the range: one with no usable time, and
    one that began before it with no length, up to the longest call."""
    if ts is None:
        return True
    lasted = LONGEST_S if duration_s is None else duration_s
    return ts <= window.end_utc and (window.start_utc - ts).total_seconds() <= lasted


__all__ = ("Spoken", "maybe_spoken", "names_a_message")

"""Time-zone check: did the record happen inside the claimed window?

Windows arrive resolved to UTC, so the comparison is exact. The detail shows each record in
its phone's own zone (devices.timezone) next to the time the report printed. A report can
print UTC+0 for a phone set to New York, and reading that printed date is the classic mistake
this check exists to catch.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from datetime import datetime

from core.audit.checks._common import (
    CALL_CHANNEL,
    TEXT_MATCH,
    CaseData,
    Key,
    Row,
    _ts,
    apps_not_read,
    calls_for_accounts,
    calls_with_no_side,
    channel_maybe,
    channel_ok,
    in_window,
    incomplete,
    involves_all,
    local_str,
    may_be_between,
    messages_with_text,
    owners_calls,
    owners_messages,
    parties,
    phone_side,
    sentence_aligned,
    sentences,
    window_str,
    zone_notes,
)
from core.audit.checks.base import TemplateCheck
from core.contracts import AssumptionParams, CheckOutcome, CheckResult, Fidelity, TimeWindow


class TimeCheck(TemplateCheck):
    """Pass if a picked record falls in the window. Fail only for messages picked by their
    exact words, when every copy has a known time outside the window: the record the claim
    describes exists, at another time. Calls are picked by their parties, not their content,
    so a call outside the window could be a different call, and is never a fail. A call
    picked with an app beside "call" ("a Signal call": channels call and Signal) is a call on
    that app only; "call" alone admits every app's calls. A call row that leaves the phone's
    own side blank (an iOS call log, or a UFDR's, names only the other side) is a call between
    the phone's owner and that side when the phone's one confirmed device_owner stipulation
    makes one of the two parties its owner, as the caller check reads it. A received message
    that stores no receiver (LEAPP's received SMS and MMS) is to the phone's owner on the
    same terms.

    A call with a stated length (or "answered", at least one second) fails when every call
    between the two sides (two parties, or one party and the one phone searched) in the window
    has a recorded length outside it (policy P1, Arsh, 2026-12-09). A call between them with no
    length or no usable time, a call with a party on it that names no other side, and a call
    on the phone that names no side at all keep it open when its length is unknown or inside
    the range. So does a call that may fit between one party and a number no confirmed link or
    stipulation ties to anyone, when the other party is a person (Arsh, 2026-12-21). A call
    logged as neither incoming nor outgoing never passes a length; it holds it open. A call the
    log does not hold is not seen, and the detail says so."""

    name = "time"
    # 1.0.2: a call is on the app named beside "call". 1.0.3: the text match folds (TEXT_MATCH).
    # 1.1.0: a message that holds the words only inside a longer sentence (sentence_aligned)
    # neither passes nor fails it.
    # 1.1.1: a message with the words that names no sender or no receiver keeps it from failing
    # (Greptile on #264).
    # 1.2.0: a call row with the phone's own side blank is read as the phone owner's call.
    # 1.2.1: the searched line keeps the claim's case (str.capitalize lowercased the quote).
    # 1.3.0 (contracts 0.10.0): a message with the words that may be on the service the
    # channels name but is not stored as it (`channel_maybe`) keeps it from failing.
    # 1.4.0: a received LEAPP phone message that stores no receiver is read as to the phone's
    # owner (`owners_messages`), and a row already placed between the parties is judged by its
    # own time, never held open as unplaced (#307).
    # 1.5.0: a call whose stated length no call between the two sides in the window has fails
    # (policy P1, Arsh, 2026-12-09). A call log read only in part with no app named, and the
    # phone's own owner with that phone (one side, not two) keep it open (Claude review 2 on
    # #304). A call that may fit, between one party and a number tied to no one, keeps it open
    # when the other party is a person (Arsh, 2026-12-21; Claude duet on #304).
    version = "1.5.0"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        if p.window is None:
            raise ValueError("the time check needs a window")
        sources = data.sources_for(p.device_ids)
        found = parties(data, p)
        party_ids = [data.account_ids(x.keys) for x in found]
        by_text = bool(p.quoted_text)
        length = None if by_text else p.duration_s
        if by_text:
            rows = messages_with_text(data, p.quoted_text or "")
            what = f"messages containing {p.quoted_text!r} ({TEXT_MATCH})"
        else:
            rows = calls_for_accounts(data, set().union(*party_ids))
            what = "calls"
            if length is not None:
                what += f" lasting {length[0]} to {length[1]} s"
        if found:
            what += " between " + " and ".join(x.describe() for x in found)
        apps = {c.strip().lower() for c in p.channels} - {CALL_CHANNEL}
        everyone = set().union(*party_ids) if party_ids else set()
        # A message with the words that may be the one described, on the service the claim
        # names, though the source does not say so: it never passes, and keeps a fail away.
        other_service = [
            r
            for r in rows
            if by_text
            and r.source_id in sources
            and channel_maybe(r, p.channels)
            and (
                not party_ids
                or involves_all(r, party_ids)
                # as `unplaced` below: with one party named, an incomplete message from anyone
                # may be to that party (CodeRabbit on #289)
                or (
                    incomplete(r)
                    and (len(party_ids) == 1 or r.sender is None or r.sender in everyone)
                )
            )
        ]
        rows = [
            r
            for r in rows
            if r.source_id in sources
            and channel_ok(r, p.channels)
            and (by_text or not apps or r.app.strip().lower() in apps)
        ]
        rows_before = rows
        owner_calls = (
            set() if by_text or len(party_ids) != 2 else owners_calls(data, p, rows, party_ids)
        )
        # 1.4.0: a received message that stores no receiver is to the phone's owner
        # (`owners_messages`), as a call naming only the other side is (`owners_calls`)
        owner_msgs = owners_messages(data, p, rows, party_ids) if len(party_ids) == 2 else set()
        owner_rows = owner_calls | owner_msgs
        owner_note = " ".join(
            n
            for n in (
                f"{', '.join(sorted(owner_calls))} "
                f"{'names' if len(owner_calls) == 1 else 'name'} only the other side; each is "
                "read as a "
                "call with the phone's owner by the phone's one confirmed device_owner "
                "stipulation, not by an account on the row."
                if owner_calls
                else "",
                f"{', '.join(sorted(owner_msgs))} "
                f"{'stores' if len(owner_msgs) == 1 else 'store'} no receiver; each was received "
                "on the phone, so it is read as to the phone's owner by the phone's one confirmed "
                "device_owner stipulation, not by an account on the row."
                if owner_msgs
                else "",
            )
            if n
        ).rstrip(".")
        rows = [
            r for r in rows if not party_ids or involves_all(r, party_ids) or r.id in owner_rows
        ]
        # A message with the words that names no sender or no receiver (a LEAPP chat names a
        # sender only) may be the one the claim describes, so it keeps the check from failing.
        # A row read as the phone owner's (1.4.0) is judged by its own time instead; any other
        # incomplete row, one-party claims included, still holds it open (Claude review on
        # #307).
        unplaced = [
            r
            for r in rows_before
            if party_ids
            and r.id not in owner_rows
            and incomplete(r)
            # With one party named, a message from anyone may be to that party (CodeRabbit on
            # #264); with two, a known sender must be one of them.
            and (len(party_ids) == 1 or r.sender is None or r.sender in everyone)
            and (length is None or _fits(r, length))
        ]
        pool = rows_before
        between = rows
        held: list[Row] = []
        if length is not None:
            # A call with no recorded duration never matches a stated duration.
            rows = [r for r in rows if _fits(r, length)]
            # A call the phone logged as neither incoming nor outgoing (missed, or direction
            # unknown, as an Android voicemail row imports) may hold a recording's length, not
            # the call's: it never passes a stated length or "answered", and it holds the
            # check open (overseer, 2026-12-15; until call kinds mark voicemail).
            odd = _not_connected(data, rows)
            # only one that may be the claim's call holds it (Claude review on #304)
            held = [
                r
                for r in rows
                if r.id in odd and (r.ts_utc is None or in_window(r.ts_utc, p.window))
            ]
            rows = [r for r in rows if r.id not in odd]
        # first letter only: str.capitalize() lowercased the claim's quote and the parties
        # (fidelity validation on #287)
        lead = what[:1].upper() + what[1:]
        searched = f"{lead} in {', '.join(sources)}; window {window_str(p.window)}."
        notes = [n for x in found for n in x.notes] + zone_notes(data, p.window, sources)
        # The two sides: two parties, or one party and the one phone whose log is searched
        # ("the SECOND PHONE received a call from (919) 205-9852 that lasted about four
        # minutes"): a call on that phone's log with the number is a call between the two.
        # A party who holds an account on that phone (its stipulated owner) is that phone's own
        # side, not the other one: rows naming only the other number are then never seen
        # (Claude review 2 on #304).
        own = {a.id for a in data.accounts.values() if a.device_id in set(p.device_ids)}
        two_sides = len(party_ids) == 2 or (
            len(party_ids) == 1 and len(p.device_ids) == 1 and not party_ids[0] & own
        )
        if not rows and held:
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    [
                        owner_note,
                        "Fits the length but logged as neither incoming nor outgoing, so its "
                        "length may be a voicemail's, not the call's: "
                        + "; ".join(
                            f"{r.id} at {local_str(data, r)}, {r.duration_s} s" for r in held
                        ),
                    ],
                    notes,
                ),
                [r.id for r in held],
                sources,
            )
        if not rows and length is not None and two_sides:
            failed = self._wrong_length(
                data, p, length, pool, between, owner_rows, party_ids, sources, owner_note
            )
            if failed is not None:
                lines, ids = failed
                return self.done(
                    assumption_id,
                    CheckOutcome.FAIL,
                    searched,
                    sentences(lines, notes),
                    ids,
                    sources,
                )
        if not rows:
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences("None found. Not found does not mean it did not happen", notes),
                [],
                sources,
            )

        inside: list[Row] = []
        outside: list[Row] = []
        unknown: list[Row] = []
        partial: list[Row] = []  # the words only inside a longer sentence: never pass or fail
        for row in rows:
            if by_text and not sentence_aligned(p.quoted_text or "", row.text or ""):
                partial.append(row)
            elif row.ts_utc is None:
                unknown.append(row)
            elif in_window(row.ts_utc, p.window):
                inside.append(row)
            else:
                outside.append(row)

        def show(label: str, group: list[Row]) -> str:
            if not group:
                return ""
            return f"{label}: " + "; ".join(f"{r.id} at {local_str(data, r)}" for r in group)

        lines = [
            owner_note,
            show("Inside the window", inside),
            show("Outside the window", outside),
            show("No usable time", unknown),
            *(
                f"{r.id} holds the words only inside a longer sentence, so it may not say what"
                f" the claim quotes, and its time is not used; the whole message reads"
                f" {r.text!r}"
                for r in partial
            ),
        ]
        # record_ids are the records the outcome rests on.
        ids = [r.id for r in inside + outside + unknown + partial]
        if inside:
            outcome, ids = CheckOutcome.PASS, [r.id for r in inside]
        elif (
            outside and not unknown and not partial and by_text and not (unplaced or other_service)
        ):
            outcome = CheckOutcome.FAIL
        else:
            outcome = CheckOutcome.INCONCLUSIVE
            if outside and unplaced:
                lines.append(
                    f"{len(unplaced)} messages with the words name no sender or no receiver, so "
                    f"one may be the message described: {', '.join(r.id for r in unplaced)}"
                )
                # The outcome rests on them too (CodeRabbit on #264).
                ids = list(dict.fromkeys(ids + [r.id for r in unplaced]))
            if outside and other_service:
                lines.append(
                    f"{len(other_service)} messages with the words do not say they went by "
                    f"{' or '.join(p.channels)}, and may have: "
                    f"{', '.join(r.id for r in other_service)}"
                )
                ids = list(dict.fromkeys(ids + [r.id for r in other_service]))
            if outside and not by_text:
                lines.append("Calls are matched by their parties only, so these may be other calls")
        return self.done(assumption_id, outcome, searched, sentences(lines, notes), ids, sources)

    def _wrong_length(
        self,
        data: CaseData,
        p: AssumptionParams,
        length: tuple[int, int],
        pool: list[Row],
        between: list[Row],
        owner_rows: set[str],
        party_ids: list[set[str]],
        sources: list[str],
        owner_note: str,
    ) -> tuple[list[str], list[str]] | None:
        """The lines and record ids of a fail when every call between the two sides in the
        window has a recorded length outside `length` (policy P1), else None. Any call that may
        be the claim's call and whose length is unknown or fits keeps it open: one between them
        with no usable time, one with a party on it that names no other side, one on the
        phone that names no side at all, and one between a party and a number tied to no one
        when the other party is a person."""
        window = p.window
        if window is None:
            return None
        lo, hi = length

        def may_fit(r: Row) -> bool:
            return r.duration_s is None or lo <= r.duration_s <= hi

        timed = [r for r in between if r.ts_utc is not None and in_window(r.ts_utc, window)]
        if not timed or any(r.duration_s is None for r in timed):
            return None
        # A missed or direction-unknown row's length may be a voicemail's, not the call's, so it
        # never shows the call had another length (Claude review on #304).
        if _not_connected(data, timed):
            return None
        apps = {c.strip().lower() for c in p.channels} - {CALL_CHANNEL}
        # A source that did not read a named app in full may not hold the claim's call at all
        # (Claude review on #304). With no app named, the phone's call log is what the claim
        # is read against, and the detail says which apps the source read only in part.
        partial = [m for sid in sources if (m := apps_not_read(data, sid, apps))]
        if apps and partial:
            return None
        # With no app named, a source that did not read the phone's call log in full may not
        # hold the claim's call (Claude review 2 on #304).
        if not apps and any(apps_not_read(data, sid, {_NATIVE_CALL_LOG}) for sid in sources):
            return None

        # A missed or direction-unknown row that may be the claim's call holds it open whatever
        # its length, which may be a voicemail's (Grok round 1 on #304); a connected row of
        # another length does not.
        def may_be_it(r: Row) -> bool:
            return may_fit(r) or r.id in odd

        candidates = [
            r for r in [*between, *pool, *calls_with_no_side(data, sources)] if r.kind == "call"
        ]
        odd = _not_connected(data, candidates)
        if any(r.ts_utc is None and may_be_it(r) for r in between):
            return None
        # With one party every row naming it is already between the two sides.
        a_ids, b_ids = party_ids if len(party_ids) == 2 else (set(), set())
        unplaced = [
            r
            for r in pool
            if len(party_ids) == 2
            and r.id not in owner_rows
            and incomplete(r)
            and may_be_between(r, a_ids, b_ids)
            and (r.ts_utc is None or in_window(r.ts_utc, window))
            and may_be_it(r)
        ]
        # With one party and the phone, a call on the phone's log with one side blank (a
        # withheld number) may be that party's call (Claude review on #304).
        one_side = [] if len(party_ids) == 2 else _calls_with_one_side(data, sources)
        if any(
            (ts is None or in_window(ts, window))
            and (dur is None or lo <= dur <= hi or direction not in _CONNECTED)
            for ts, dur, direction in one_side
        ):
            return None
        # A call another app placed through the phone's call service imports with app
        # 'unknown' and no sides, so it may be the named app's call (Claude review on #304).
        sideless = [
            r
            for r in calls_with_no_side(data, sources)
            if (not apps or r.app.strip().lower() in apps | {"unknown"})
            and (r.ts_utc is None or in_window(r.ts_utc, window))
            and may_be_it(r)
        ]
        # A call of a length that may fit, in the window, between one party who is a person and
        # a number no confirmed link or stipulation ties to anyone: that number is "a side that
        # cannot be placed" (signed P1), since it may be the other person's, so the claim stays
        # open for the examiner (Arsh, 2026-12-21, "Keep it open (Unproven)"; Claude duet on
        # #304). A party the claim gives as a number or handle is that account only, so another
        # number is not it.
        untied = _calls_to_untied(
            data, p, pool, between, party_ids, window, may_be_it, sources, apps
        )
        if unplaced or sideless or untied:
            return None
        lines = [
            owner_note,
            f"Every call between them in the window has a recorded length outside {lo} to {hi} s: "
            + "; ".join(f"{r.id} at {local_str(data, r)}, {r.duration_s} s" for r in timed),
            "A call the log does not hold is not seen",
            *partial,
            *(
                f"{sid} is a curated report, so it may omit calls"
                for sid in sources
                if data.sources[sid].fidelity is not Fidelity.FULL_EXTRACTION
            ),
        ]
        return lines, [r.id for r in timed]


def _tied_keys(data: CaseData) -> set[Key]:
    """The keys of every account a confirmed device_owner stipulation or a confirmed identity
    link ties to a person (`person_party`)."""
    owned = {device for _stip, device, _pid, status in data.stipulations if status == "confirmed"}
    linked = {account for _link, account, _pid in data.links}
    return {a.key for a in data.accounts.values() if a.device_id in owned or a.id in linked}


def _calls_to_untied(
    data: CaseData,
    p: AssumptionParams,
    pool: list[Row],
    between: list[Row],
    party_ids: list[set[str]],
    window: TimeWindow,
    may_be_it: Callable[[Row], bool],
    sources: list[str],
    apps: set[str],
) -> list[Row]:
    """Calls in the window (or with no usable time) that may be the claim's call, with one side
    and, on the other, only accounts no confirmed link or stipulation ties to anyone, where the
    party that number may stand for is a person (`parties` lists persons first): that number may
    be the person's. With two parties, the one side is a party; with one party and the one phone
    searched, it is that phone's own line (overseer probe on #304). A row that names only the
    untied number and leaves the phone's own side blank (iOS, UFDR and some LEAPP rows) is a
    call with that phone's line, and gives what the same call with that line named gives: it
    counts on a phone whose one confirmed device_owner is a party or that holds an account of a
    party, or on the one phone searched (Claude duet and overseer probe on #304)."""
    tied = _tied_keys(data)
    persons = len(p.person_ids)
    placed = {r.id for r in between}

    def untied(account_ids: Iterable[str]) -> bool:
        ids = list(account_ids)
        return bool(ids) and all(
            (acc := data.accounts.get(aid)) is None or acc.key not in tied for aid in ids
        )

    def open_calls(rows: list[Row]) -> list[Row]:
        # a row logged as neither way may be the claim's call whatever its length, here as in
        # `may_be_it` (overseer probe on #304)
        odd = _not_connected(data, rows)
        return [
            r
            for r in rows
            if r.kind == "call"
            and r.id not in placed
            and (r.ts_utc is None or in_window(r.ts_utc, window))
            and (may_be_it(r) or r.id in odd)
        ]

    def whole(rows: list[Row]) -> list[Row]:
        return [r for r in rows if not incomplete(r)]

    # rows naming one untied account only, the phone's own side blank, with the phone they are on
    everyone = set().union(*party_ids) if party_ids else set()
    blank = [
        (r, device)
        for r, device in _calls_naming_one_side(data, sources, apps)
        if not r.accounts & everyone and untied(r.accounts)
    ]
    held = {r.id for r in open_calls([r for r, _device in blank])}

    def one_side_untied(r: Row, side: set[str]) -> bool:
        return bool(
            (r.sender in side and untied(r.recipients))
            or (set(r.recipients) & side and untied([r.sender] if r.sender else []))
        )

    if len(party_ids) == 1:
        if persons != 1 or len(p.device_ids) != 1:
            return []  # a party given as a number or handle is that account only
        own = {a.id for a in data.accounts.values() if a.device_id in set(p.device_ids)}
        line = [
            r
            for r in calls_for_accounts(data, own)
            if r.source_id in sources and (not apps or r.app.strip().lower() in apps)
        ]
        searched = set(p.device_ids)
        return [r for r in open_calls(whole(line)) if one_side_untied(r, own)] + [
            r for r, device in blank if r.id in held and device in searched
        ]
    if len(party_ids) != 2:
        return []
    out = []
    for r in open_calls(whole(pool)):
        for i, mine in enumerate(party_ids):
            if 1 - i >= persons:
                continue  # the other party is given as an account: another number is not it
            if one_side_untied(r, mine):
                out.append(r)
                break
    pids: list[str | None] = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
    for r, device in blank:
        # The blank side is the phone's own line, so the row gives what the same call with that
        # line named gives: the phone's side is the party its one confirmed device_owner makes
        # it, or the party holding an account on the phone (a party given as the phone's own
        # number; overseer probe M12 on #304). The other party, whom the number may be, must be
        # a person.
        line = {a.id for a in data.accounts.values() if device and a.device_id == device}
        at = {i for i, ids in enumerate(party_ids) if ids & line}
        if (owner_at := phone_side(data, device, pids)) is not None:
            at.add(owner_at)
        if r.id in held and len(at) == 1 and 1 - min(at) < persons:
            out.append(r)
    return out


def _calls_naming_one_side(
    data: CaseData, sources: list[str], apps: set[str]
) -> list[tuple[Row, str | None]]:
    """Every call on the sources (on the named apps, if any) that names an account on one side
    only and leaves the other blank, with the device it is on."""
    one_side = dict(
        data.conn.execute(
            "SELECT id, device_id FROM calls"
            " WHERE (from_account_id IS NULL) != (to_account_id IS NULL)"
            " AND source_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(sources)),),
        )
    )
    if not one_side:
        return []
    named = {
        a
        for (a,) in data.conn.execute(
            "SELECT COALESCE(from_account_id, to_account_id) FROM calls"
            " WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(one_side)),),
        )
    }
    return [
        (r, one_side[r.id])
        for r in calls_for_accounts(data, named)
        if r.id in one_side and (not apps or r.app.strip().lower() in apps)
    ]


def _calls_with_one_side(
    data: CaseData, sources: list[str]
) -> list[tuple[datetime | None, int | None, str | None]]:
    """(time, length, direction) of every call on the sources whose only side set is one of the
    phone's own accounts: the other side (a withheld number) may be anyone."""
    return [
        (_ts(ts), dur, direction)
        for ts, dur, direction in data.conn.execute(
            "SELECT c.ts_utc, c.duration_s, c.direction FROM calls c JOIN accounts a"
            " ON a.id = COALESCE(c.from_account_id, c.to_account_id)"
            " WHERE (c.from_account_id IS NULL) != (c.to_account_id IS NULL)"
            " AND a.device_id IS NOT NULL"
            " AND c.source_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(sources)),),
        )
    ]


# the phone's own call log, as an import lists it among the apps it read in full
# (core/ingest/leapp.py apps_read_in_full)
_NATIVE_CALL_LOG = "unknown"


# the directions of a call the phone logged as connected one way or the other
_CONNECTED = frozenset({"incoming", "outgoing"})


def _not_connected(data: CaseData, rows: list[Row]) -> set[str]:
    """The ids of call rows the phone logged as neither incoming nor outgoing."""
    ids = [r.id for r in rows if r.kind == "call"]
    if not ids:
        return set()
    found = data.conn.execute(
        "SELECT id FROM calls WHERE id IN (SELECT value FROM json_each(?))"
        " AND (direction IS NULL OR direction NOT IN ('incoming', 'outgoing'))",
        (json.dumps(ids),),
    )
    return {cid for (cid,) in found}


def _fits(row: Row, length: tuple[int, int]) -> bool:
    return row.duration_s is not None and length[0] <= row.duration_s <= length[1]

"""Time-zone check: did the record happen inside the claimed window?

Windows arrive resolved to UTC, so the comparison is exact. The detail shows each record in
its phone's own zone (devices.timezone) next to the time the report printed. A report can
print UTC+0 for a phone set to New York, and reading that printed date is the classic mistake
this check exists to catch.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from core.audit.channels import any_service, named_channels
from core.audit.checks._common import (
    ANY_LENGTH_S,
    CALL_CHANNEL,
    SIDELESS_SHOWN,
    CaseData,
    Key,
    Party,
    Row,
    apps_not_read,
    call_devices,
    calls_also_naming,
    calls_for_accounts,
    calls_with_no_side,
    channel_maybe,
    channel_ok,
    confirmed_others,
    form_accounts,
    in_window,
    incomplete,
    involves_all,
    length_fits,
    local_str,
    may_be_between,
    may_be_same_line,
    messages_with_text,
    names_on,
    none_found,
    not_shown_as_sent,
    only_inside,
    other_form_rows,
    owners_calls,
    owners_messages,
    parties,
    sentence_aligned,
    sentences,
    text_match,
    two_texts,
    why_service,
    why_unplaced,
    window_str,
    writes_two_lengths,
    zone_notes,
)
from core.audit.checks._elsewhere import (
    by_a_name,
    call_line,
    calls_elsewhere,
    far_from,
    message_line,
    messages_elsewhere,
    names_no_app,
    on_apps,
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
    the range. So does any call with a number no confirmed link or stipulation ties to anyone,
    unless a closed list of reasons shows it is not the claim's call (`_untied_calls`; Arsh,
    2026-12-21); the detail names the calls that hold it. A call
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
    # #304). A call with a number tied to no one keeps it open unless a closed list of reasons
    # dismisses it (Arsh, 2026-12-21; Claude duet and overseer ruling on #304).
    # 1.6.0: a quoted message or a call on an account that may write a party's number in
    # another spelling or form keeps it from failing (`form_accounts`, `other_form_rows`); no
    # two spellings are read as one party's. A row that may name one line twice, in two
    # spellings, reads with no side and keeps it from failing (`_sides`, import check
    # 2026-12-16 F1; Claude duet on 8262f6d; overseer on 60b09be).
    # 1.6.1: wording only: held rows are named each with its own reason, and calls are
    # called calls
    # (fidelity check, 2026-12-22).
    # 1.6.2: wording only: a time LEAPP holds as a bare number is named beside it, "(printed
    # 1706799845 (UTC epoch seconds))" (`local_str`, #392).
    # 1.6.3: a source's "Mms" may be RCS too, and only a LEAPP source tells the phone's
    # services apart (`_common.py`).
    # 1.6.4: a Skype id is one id with and without Skype's own "8:" before it (`norm_identifier`).
    # 1.6.5: "on or about March 13" passes on that day or stays open, never fails (`about_a_day`).
    # 1.6.6: a call logged at 0 seconds never fails a claim that gives only a longest length.
    # 1.6.7: a record that holds two different texts is never the message found (`two_texts`). A
    # call that writes two different lengths was answered when both are above 0 (`length_fits`);
    # beside any other length it is named and stays open.
    # 1.6.8: a date outside 1990 to the import day plus two days is no usable time
    # (core/usable_time.py).
    # 1.6.9: a message the source does not show as sent (a draft, one that failed) never dates a
    # claim, and never fails one. A sent MMS with the words that names another receiver, where its
    # source may leave out others, keeps it from failing (`may_name_more`).
    # 1.6.10: a phone whose stated zone names a folder of zones ("America") has no zone code reads,
    # where it stopped the audit (`tz_for`). Words that leave room for the time ("shortly after 9
    # p.m.", "at midnight on March 12") hold a fail open where another reading passes
    # (`base._loose_time`).
    # 1.6.11: a fail on a call's length also reads the calls on other apps, when the claim names
    # none, and another phone's log (`_elsewhere.py`); a message that may be the one described
    # keeps a fail away and is named; "None found" is said only when no message holds the words;
    # a claim's "text message" reads any phone message service on the app (`any_service`); and
    # an account the export shows by name only is that one account, never every account shown so
    # (`account_key`), and one with two confirmed users never settles which of them it was
    # (`_shared_accounts`). A party written by a name the export shows may be on another number
    # too, so a message or call with a number nobody is tied to keeps a fail away (`by_a_name`).
    # 1.6.12: a time the claim calls approximate holds a fail open where a record up to half an hour
    # from it passes (`base._about_a_time`), and a round length ("two minutes") where a call is
    # at most 5% short of it, at least 5 seconds (`base._rounded_length`).
    # 1.6.13: where a name the claim writes may be on another account too, by a saved contact or in
    # other letters, the answer stands only if that account gives the same (`Party.also`).
    # 1.6.14: the quoted words cut no number and no word short ("need 2" in "need 2.5", "I can" in
    # "I can't"), and every shape of quote mark is one (`holds_quote`).
    version = "1.6.14"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        if p.window is None:
            raise ValueError("the time check needs a window")
        sources = data.sources_for(p.device_ids)
        found = parties(data, p)
        party_ids = [data.account_ids(x.keys) for x in found]
        by_text = bool(p.quoted_text)
        length = None if by_text else p.duration_s
        if by_text:
            rows = with_words = messages_with_text(data, p.quoted_text or "")
            what = f"messages containing {p.quoted_text!r} ({text_match(p.quoted_text or '')})"
            if any_service(p.channels):
                what += (
                    f" on {', '.join(named_channels(p.channels))} or stored as any phone message"
                    " service"
                )
        else:
            rows = calls_for_accounts(data, set().union(*party_ids))
            with_words = []
            # which app's calls: the lines below speak of those alone
            called_on = {c.strip().lower() for c in p.channels} - {CALL_CHANNEL}
            what = f"calls on {on_apps(called_on)}" if called_on else "calls"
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
                or (r.more_receivers and (len(party_ids) == 1 or r.sender in everyone))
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
            # its source may leave out a receiver of a sent MMS
            and (incomplete(r) or (r.more_receivers and not involves_all(r, party_ids)))
            # With one party named, a message from anyone may be to that party (CodeRabbit on
            # #264); with two, a known sender must be one of them.
            and (len(party_ids) == 1 or r.sender is None or r.sender in everyone)
            and (length is None or _fits(data, r, length))
        ]
        # A message with the words on an account that may write a party's number in a
        # another spelling or form (`other_forms`) may be the one described too, so it
        # keeps the check from failing (Claude review on #323). Read over the rows with the
        # words before the party filter, as such an account is no party's.
        forms: set[str] = set()
        if by_text and found:
            forms = form_accounts(data, found, party_ids)
            seen = {r.id for r in unplaced}
            unplaced += [r for r in rows_before if r.accounts & forms and r.id not in seen]
        pool = rows_before
        between = rows
        held: list[Row] = []
        if length is not None:
            # A call with no recorded duration never matches a stated duration.
            rows = [r for r in rows if _fits(data, r, length)]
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
                            f"{r.id} at {local_str(data, r)}, {_lasted(data, r)}" for r in held
                        ),
                    ],
                    notes,
                ),
                [r.id for r in held],
                sources,
            )
        twice = [
            r
            for r in between
            if length is not None
            and r.kind == "call"
            and writes_two_lengths(data, r.id)
            and (r.ts_utc is None or in_window(r.ts_utc, p.window))
            and r not in rows
        ]
        length_open = "Writes two different lengths in one record, so how long it lasted is open: "
        length_open += "; ".join(f"{r.id} at {local_str(data, r)}" for r in twice)
        if not rows and twice:
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences([owner_note, length_open], notes),
                [r.id for r in twice],
                sources,
            )
        # A call of the length on another day is another call: it settles nothing about those in
        # the window (policy P1 reads them alone). One on the day of a stated clock time may be
        # the claim's, its minute misstated (a redial after a call that dropped).
        if (
            not (held or twice)
            and length is not None
            and two_sides
            and not any(r.ts_utc is None or _on_a_day_of(r.ts_utc, p.window) for r in rows)
        ):
            failed = self._wrong_length(
                data, p, length, pool, between, owner_rows, found, party_ids, sources, owner_note
            )
            if failed is not None:
                outcome, lines, ids = failed
                if rows:
                    lines.append(
                        "A call of that length is outside the window: "
                        + "; ".join(f"{r.id} at {local_str(data, r)}" for r in rows)
                    )
                return self.done(
                    assumption_id,
                    outcome,
                    searched,
                    sentences(lines, notes),
                    ids,
                    sources,
                )
        # the calls between the two in the window that lasted another time are said, whatever the
        # outcome rests on
        short = [
            r
            for r in between
            if length is not None
            and r.ts_utc is not None
            and in_window(r.ts_utc, p.window)
            and r.duration_s is not None
            and r not in rows
            and r not in held
            and r not in twice
        ]
        not_that_long = (
            "Calls between them in the window that lasted another time: "
            + "; ".join(f"{r.id} at {local_str(data, r)}, {r.duration_s} s" for r in short)
            if short
            else ""
        )
        # a message with the words the search above passes over that may be the one described
        maybe = (
            messages_elsewhere(
                data,
                p,
                with_words,
                party_ids,
                sources,
                p.window,
                [*(r.id for r in rows), *(r.id for r in unplaced), *(r.id for r in other_service)],
            )
            if by_text
            else []
        )
        maybe_lines = [message_line(data, r, why) for r, why in maybe[:SIDELESS_SHOWN]]
        if maybe[SIDELESS_SHOWN:]:
            maybe_lines.append(f"{len(maybe) - SIDELESS_SHOWN} more messages may be it too")
        if not rows:
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    *self._not_found(
                        data,
                        p,
                        pool,
                        unplaced,
                        other_service,
                        [r for r, _ in maybe],
                        forms,
                        party_ids,
                    ),
                    not_that_long,
                    maybe_lines,
                    "Not found does not mean it did not happen",
                    notes,
                ),
                [r.id for r in [*unplaced, *other_service, *(m for m, _ in maybe)]]
                if by_text
                else [],
                sources,
            )

        inside: list[Row] = []
        outside: list[Row] = []
        unknown: list[Row] = []
        partial: list[Row] = []  # the words only inside a longer sentence: never pass or fail
        torn: list[Row] = []  # a record of two texts: the same (two_texts)
        unsent: list[Row] = []  # the source does not show it as sent: the same
        for row in rows:
            if by_text and two_texts(row):
                torn.append(row)
            elif by_text and row.id in data.not_sent:
                unsent.append(row)
            elif by_text and not sentence_aligned(p.quoted_text or "", row.text or ""):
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
                f"{r.id} {only_inside(p.quoted_text or '')}, so it may not say what"
                f" the claim quotes, and its time is not used; the whole message reads"
                f" {r.text!r}"
                for r in partial
            ),
            *(two_texts(r) for r in torn),
            *(not_shown_as_sent(r) for r in unsent),
        ]
        # record_ids are the records the outcome rests on.
        ids = [r.id for r in inside + outside + unknown + partial + torn + unsent]
        if inside:
            outcome, ids = CheckOutcome.PASS, [r.id for r in inside]
        elif (
            outside
            and not (unknown or partial or torn or unsent)
            and by_text
            and not (unplaced or other_service or maybe)
        ):
            outcome = CheckOutcome.FAIL
        else:
            outcome = CheckOutcome.INCONCLUSIVE
            if outside and unplaced:
                noun = "message" if by_text else "call"
                lines += why_unplaced(
                    data,
                    unplaced,
                    forms,
                    party_ids,
                    "messages with the words" if by_text else "calls",
                    f"one may be the {noun} described",
                    "name no sender or no receiver" if by_text else "name only one side",
                )
                # The outcome rests on them too (CodeRabbit on #264).
                ids = list(dict.fromkeys(ids + [r.id for r in unplaced]))
            if outside and other_service:
                lines += why_service(other_service, p.channels, "messages with the words")
                ids = list(dict.fromkeys(ids + [r.id for r in other_service]))
            if outside and maybe:
                lines += maybe_lines
                ids = list(dict.fromkeys(ids + [r.id for r, _ in maybe]))
            if twice:  # a call in the window that may be the claim's, beside one outside it
                lines.append(length_open)
                ids += [r.id for r in twice]
            if outside and not_that_long:
                lines.append(not_that_long)
            if outside and not by_text:
                lines.append("Calls are matched by their parties only, so these may be other calls")
        return self.done(assumption_id, outcome, searched, sentences(lines, notes), ids, sources)

    def _not_found(
        self,
        data: CaseData,
        p: AssumptionParams,
        pool: list[Row],
        unplaced: list[Row],
        other_service: list[Row],
        maybe: list[Row],
        forms: set[str],
        party_ids: list[set[str]],
    ) -> list[list[str]]:
        """What the check says when no record between the claim's sides was found: the records it
        did find and why each is not one, never that there are none (1.6.11)."""
        if not p.quoted_text:
            return [["None found"]]
        lines = why_unplaced(
            data,
            unplaced,
            forms,
            party_ids,
            "messages with the words",
            "one may be the message described",
            "name no sender or no receiver",
        ) + why_service(other_service, p.channels, "messages with the words")
        named = {r.id for r in [*unplaced, *other_service]}
        times = [f"{r.id} at {local_str(data, r)}" for r in [*unplaced, *other_service]]
        if times:
            shown = "; ".join(times[:SIDELESS_SHOWN])
            lines.append(f"Their times: {shown}{'; and more' if times[SIDELESS_SHOWN:] else ''}")
        others = {r.id for r in pool} - named - {r.id for r in maybe}
        if others and party_ids:
            if not all(party_ids):  # what the files hold counts those named below too
                others |= {r.id for r in maybe}
            n = f"{len(others)} message{'s' if len(others) > 1 else ''} with the words"
            sides = "both sides" if len(party_ids) > 1 else "the party"
            lines.append(
                f"{n} {'do' if len(others) > 1 else 'does'} not name {sides} the claim names"
                if all(party_ids)
                else f"The files hold {n}, but no account of a side the claim names to match"
            )
        who = "the sides" if len(party_ids) > 1 else "the party"
        first = f"No message with the words is stored as one with {who} the claim names"
        return [[first], lines] if lines or maybe else [[none_found(p.quoted_text)]]

    def _wrong_length(
        self,
        data: CaseData,
        p: AssumptionParams,
        length: tuple[int, int],
        pool: list[Row],
        between: list[Row],
        owner_rows: set[str],
        found: list[Party],
        party_ids: list[set[str]],
        sources: list[str],
        owner_note: str,
    ) -> tuple[CheckOutcome, list[str], list[str]] | None:
        """The outcome, lines and record ids of a fail when every call between the two sides in the
        window has a recorded length outside `length` (policy P1), else None. Any call that may
        be the claim's call and whose length is unknown or fits keeps it open: one between them
        with no usable time, one with a party on it that names no other side, and one on the
        phone that names no side at all. A call with a number tied to no one that no listed
        reason dismisses (`_untied_calls`) keeps it open too, and is named (INCONCLUSIVE)."""
        window = p.window
        if window is None:
            return None
        lo, hi = length

        def may_fit(r: Row) -> bool:
            return r.duration_s is None or lo <= r.duration_s <= hi

        apps = {c.strip().lower() for c in p.channels} - {CALL_CHANNEL}
        timed = [r for r in between if r.ts_utc is not None and in_window(r.ts_utc, window)]
        sides, side_ids = _two_sides(data, p, found, party_ids)
        labels = [x.label for x in found] if len(found) == 2 else [found[0].label, "the phone"]
        if not timed and names_no_app(apps):
            # nothing on the phone's own call log: the calls on its other apps are said
            others = [
                c
                for c in calls_elsewhere(data, p, sides, side_ids, sources, apps, window)
                if c.between and c.row.source_id in sources
            ]
            if others:
                return (
                    CheckOutcome.INCONCLUSIVE,
                    [
                        "No call on the phone's own call log is shown to be between them in the "
                        "window. The "
                        "claim names no app, and these calls between them are on other apps: "
                        + "; ".join(call_line(data, c, labels) for c in others[:SIDELESS_SHOWN]),
                    ],
                    [c.row.id for c in others[:SIDELESS_SHOWN]],
                )
        if not timed or any(r.duration_s is None for r in timed):
            return None
        # "called for less than a minute": a call logged at 0 seconds may be that call
        if lo == 1 and hi < ANY_LENGTH_S and any(r.duration_s == 0 for r in timed):
            return None
        # A missed or direction-unknown row's length may be a voicemail's, not the call's, so it
        # never shows the call had another length (Claude review on #304).
        if _not_connected(data, timed):
            return None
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
        # A call with a number no confirmed link or stipulation ties to anyone is "a side that
        # cannot be placed" (signed P1): it may be a party's, so the claim stays open for the
        # examiner unless a listed reason shows it is not the claim's call (Arsh, 2026-12-21,
        # "Keep it open (Unproven)"; overseer ruling on #304: one closed list, not row shapes).
        untied = [
            r
            for r, why in _untied_calls(data, p, between, party_ids, window, length, sources, apps)
            if why is None
        ]
        if unplaced or sideless:
            return None
        # A call that names one line twice (`_sides`) lost a side, so who was on it is not known:
        # it may be the claim's call when one of its spellings may be a party's line, or with
        # one party the phone's own, whatever the number of parties (Claude duet on 43fa6ee).
        doubled = _doubled_calls(data, p, party_ids, sources, apps, window)
        doubled_odd = _not_connected(data, doubled)
        doubled = [r for r in doubled if may_fit(r) or r.id in doubled_odd]
        if doubled:
            return (
                CheckOutcome.INCONCLUSIVE,
                [
                    owner_note,
                    "A call that may name one phone line twice, in two spellings, does not show "
                    "who else was on it, so it may be the claim's call: "
                    + "; ".join(
                        f"{r.id} at {local_str(data, r)}, {_lasted(data, r)}" for r in doubled
                    ),
                ],
                [r.id for r in doubled],
            )
        # A call on a party's number in another spelling or form ("+1" or not, "tel:+1...",
        # "+1 ...;ext=4") may be the claim's call, as
        # the caller and count checks hold it (Claude duet review on 26a95cb). With one party
        # and the phone, the other side is the phone's own lines.
        form_rows, _ = other_form_rows(
            data,
            sides,
            side_ids,
            sources,
            sorted(apps) or [CALL_CHANNEL],
            window,
            messages=False,
            skip=[r.id for r in between],
        )
        form_odd = _not_connected(data, form_rows)
        held_forms = [r for r in form_rows if may_fit(r) or r.id in form_odd]
        # nor does one that names several people on a side, the first of them stored
        several, several_line = calls_also_naming(
            data,
            sides,
            side_ids,
            sources,
            sorted(apps) or [CALL_CHANNEL],
            window,
            pids=[*p.person_ids, *([None] if p.account_ids or p.handles else [])],
            skip=[r.id for r in between],
        )
        if any(may_be_it(r) or r.id in _not_connected(data, several) for r in several):
            ids = [r.id for r in several[:SIDELESS_SHOWN]]
            return CheckOutcome.INCONCLUSIVE, [owner_note, several_line], ids
        if held_forms:
            own = side_ids[0] | side_ids[1]
            on = set().union(*(r.accounts for r in held_forms))
            others = confirmed_others(data, on, own)
            # calls whose every number is a party's or, by a confirmed fact, someone else's
            known = [r for r in held_forms if r.accounts & others and r.accounts <= own | others]
            known_ids = {r.id for r in known}
            maybe = [r for r in held_forms if r.id not in known_ids]
            lines = [owner_note]
            theirs = names_on(data, known, others)
            for group, reason in (
                (
                    maybe,
                    "A call on a party's number in a spelling the checks do not read as the same "
                    "number, or on a number written so like it that they do not rule it out, may "
                    "be the claim's call",
                ),
                (
                    known,
                    f"A call on a number confirmed as someone else's ({theirs}), written so like a "
                    "party's number that the checks do not rule it out",
                ),
            ):
                if group:
                    calls = (f"{r.id} at {local_str(data, r)}, {_lasted(data, r)}" for r in group)
                    lines.append(f"{reason}: " + "; ".join(calls))
            return CheckOutcome.INCONCLUSIVE, lines, [r.id for r in held_forms]
        if untied:
            # the guard: a row no listed reason dismisses keeps it open, and is named
            return (
                CheckOutcome.INCONCLUSIVE,
                [
                    owner_note,
                    "A call with a number no confirmed link or stipulation ties to anyone may be "
                    "the claim's call: "
                    + "; ".join(
                        f"{r.id} at {local_str(data, r)}, {_lasted(data, r)}" for r in untied
                    ),
                ],
                [r.id for r in untied],
            )
        # On another app when the claim names none, and in a log the claim does not name: a call
        # there that may be the claim's holds this open, and the rest are said.
        seen = [r.id for r in between]
        others = calls_elsewhere(data, p, sides, side_ids, sources, apps, window, skip=seen)
        far_odd = _not_connected(data, [c.row for c in others])
        short = lo == 1 and hi < ANY_LENGTH_S  # "less than a minute" may be a call of 0 seconds
        fitting = [
            c
            for c in others
            if may_fit(c.row)
            or (short and c.row.duration_s == 0)
            # a voicemail's length, perhaps; a call logged at 0 seconds holds none
            or (c.row.id in far_odd and c.row.duration_s != 0)
        ]
        if fitting:
            return (
                CheckOutcome.INCONCLUSIVE,
                [
                    owner_note,
                    "No call between them in the window on "
                    f"{on_apps(apps)} in {', '.join(sources)} has that length. "
                    f"{far_from(fitting, sources)} may be the claim's: "
                    + "; ".join(call_line(data, c, labels) for c in fitting[:SIDELESS_SHOWN]),
                ],
                [r.id for r in timed] + [c.row.id for c in fitting[:SIDELESS_SHOWN]],
            )
        timed = sorted(
            [
                *timed,
                *(
                    c.row
                    for c in others
                    if c.between and c.row.source_id in sources and c.row.ts_utc is not None
                ),
            ],
            key=lambda r: (str(r.ts_utc), r.id),
        )
        on = f" on {on_apps(apps)}" if apps and not names_no_app(apps) else ""
        lines = [
            owner_note,
            f"Every call between them{on} in the window has a recorded length outside {lo} to {hi}"
            " s: " + "; ".join(f"{r.id} at {local_str(data, r)}, {r.duration_s} s" for r in timed),
            "A call the log does not hold is not seen",
            *partial,
            *(
                f"{sid} is a curated report, so it may omit calls"
                for sid in sources
                if data.sources[sid].fidelity is not Fidelity.FULL_EXTRACTION
            ),
        ]
        return CheckOutcome.FAIL, lines, [r.id for r in timed]


def _on_a_day_of(ts: datetime, window: TimeWindow | None) -> bool:
    """Whether a time is in the window or on a day, in its zone, that the window touches."""
    if window is None or in_window(ts, window):
        return True
    # the ends are only compared, so that a run may stand for one in another zone (`_trace`)
    day = ts.astimezone(ZoneInfo(window.tz)).replace(hour=0, minute=0, second=0, microsecond=0)
    begins, ends = (d.astimezone(UTC) for d in (day, day + timedelta(days=1)))
    return window.start_utc < ends and window.end_utc >= begins


def _two_sides(
    data: CaseData, p: AssumptionParams, found: list[Party], party_ids: list[set[str]]
) -> tuple[tuple[set[Key], set[Key]], tuple[set[str], set[str]]]:
    """The keys and accounts of the two sides of a call: two parties, or one party and the lines
    of the phone whose log is searched."""
    if len(found) == 2:
        return (found[0].keys, found[1].keys), (party_ids[0], party_ids[1])
    phone = set(p.device_ids)
    lines = [a for a in data.accounts.values() if a.device_id in phone]
    return (found[0].keys, {a.key for a in lines}), (party_ids[0], {a.id for a in lines})


def _doubled_calls(
    data: CaseData,
    p: AssumptionParams,
    party_ids: list[set[str]],
    sources: list[str],
    apps: set[str],
    window: TimeWindow,
) -> list[Row]:
    """Calls on the searched sources and apps, in the window or undated, that name one line
    twice (`_sides`) where a spelling is a party's account or may be one's line, or with one
    party the searched phone's own line: the row lost a side, so it may be a call between the
    two sides."""
    near = set().union(*party_ids) if party_ids else set()
    if len(party_ids) == 1:
        phone = set(p.device_ids)
        near |= {a.id for a in data.accounts.values() if a.device_id in phone}
    lines = [data.accounts[a] for a in near if a in data.accounts]
    touch = near | {
        a.id
        for a in data.accounts.values()
        if a.id not in near and any(may_be_same_line(data, a, b) for b in lines)
    }
    return [
        r
        for r in calls_for_accounts(data, touch)
        if r.same_line
        and r.sender is None
        and r.source_id in sources
        and (not apps or r.app.strip().lower() in apps)
        and (r.ts_utc is None or in_window(r.ts_utc, window))
    ]


def _tied_people(data: CaseData) -> dict[Key, set[str]]:
    """The persons each tied account key belongs to, by a confirmed device_owner stipulation
    (every account on the device) or a confirmed identity link (`person_party`)."""
    owners: dict[str, set[str]] = {}
    for _stip, device, pid, status in data.stipulations:
        if status == "confirmed":
            owners.setdefault(device, set()).add(pid)
    out: dict[Key, set[str]] = {}
    for a in data.accounts.values():
        if a.device_id in owners:
            out.setdefault(a.key, set()).update(owners[a.device_id])
    for _link, account, pid in data.links:
        if (acc := data.accounts.get(account)) is not None:
            out.setdefault(acc.key, set()).add(pid)
    return out


def _untied_calls(
    data: CaseData,
    p: AssumptionParams,
    between: list[Row],
    party_ids: list[set[str]],
    window: TimeWindow,
    length: tuple[int, int],
    sources: list[str],
    apps: set[str],
) -> list[tuple[Row, str | None]]:
    """Every call row on the searched sources and apps (every app when the claim names none), not
    already between the two sides, that names an account no confirmed link or stipulation ties to
    anyone (an untied number), with the reason it is not the claim's call, or None when it may be:
    that number may be a party's, so the row keeps a length open (signed P1, "a side that cannot be
    placed"; Arsh, 2026-12-21, "Keep it open (Unproven)"). The reasons form a closed list; any row
    they do not dismiss holds (overseer ruling on #304, 2026-12-21):
    (a) dated outside the window;
    (b) logged as incoming or outgoing with a stored length that does not fit;
    (c) a named side, not a party's own account (nor, with one party, a line of the phone
        searched), is tied to a person who is not a party;
    (d) no party the number could be is a person: a party given as a number or handle is that
        account only, unless it is a name the export shows (`by_a_name`), and with one party the
        row must be on the one phone searched.
    A blank side may be any line on the row's phone: a party who is a person, or a party given
    as an account the phone holds. A row that names one line twice (`_sides`) is read by the
    accounts in its `same_line` and one blank side (Claude duet on 43fa6ee)."""
    tied = _tied_people(data)
    people = set(p.person_ids)
    persons = set(range(len(p.person_ids)))
    if by_a_name(data, p, calls=True):
        persons.add(len(p.person_ids))
    lo, hi = length
    everyone = set().union(*party_ids) if party_ids else set()
    one_party = len(party_ids) == 1
    phone = set(p.device_ids) if one_party and len(p.device_ids) == 1 else set()
    lines = {a.id for a in data.accounts.values() if a.device_id in phone}
    mine = everyone | lines  # the claim's own sides, never a reason to dismiss
    untied = {a.id for a in data.accounts.values() if a.key not in tied and a.id not in mine}
    placed = {r.id for r in between}
    rows = [
        r
        for r in calls_for_accounts(data, untied)
        if r.id not in placed
        and r.source_id in sources
        and (not apps or names_no_app(apps) or r.app.strip().lower() in apps)
    ]
    devices = call_devices(data, [r.id for r in rows])
    on_phone: dict[str | None, set[str]] = {}
    for a in data.accounts.values():
        on_phone.setdefault(a.device_id, set()).add(a.id)
    connected = {r.id for r in rows} - _not_connected(data, rows)

    def may_be(side: str | None, y: int, device: str | None) -> bool:
        """Whether one side of the row (an account, or None for a blank side) may be party y."""
        if side is None:  # any line on the row's phone
            return y in persons or bool(device and party_ids[y] & on_phone.get(device, set()))
        return side in party_ids[y] or (side in untied and y in persons)

    def reason(r: Row) -> str | None:
        if r.ts_utc is not None and not in_window(r.ts_utc, window):
            return "outside the window"
        if r.id in connected and r.duration_s is not None and not lo <= r.duration_s <= hi:
            return f"connected, {r.duration_s} s"
        for side in (r.accounts | set(r.same_line)) - mine:
            acc = data.accounts.get(side)
            if acc is not None and (who := tied.get(acc.key)) and not who <= people:
                return f"{side} is tied to {', '.join(sorted(who - people))}"
        if one_party:
            # the other side is the phone searched, and a row on its log is a call with it
            return None if persons and devices.get(r.id) in phone else "not this phone's"
        if len(party_ids) != 2:
            return "no two sides"
        device = devices.get(r.id)
        sides: list[str | None] = [r.sender, *(r.recipients or (None,))]
        if r.sender is None and r.same_line:
            # a row that names one line twice: its accounts are in `same_line`, and the side it
            # lost may be any line on the row's phone (Claude duet on 43fa6ee)
            sides = [*r.same_line, None]
        for i, u in enumerate(sides):
            if u is None or u not in untied:
                continue
            for x in persons:  # the untied number is person party x
                if any(may_be(v, 1 - x, device) for j, v in enumerate(sides) if j != i):
                    return None
        return "no party it may be is a person"

    return [(r, reason(r)) for r in rows]


def _calls_with_one_side(
    data: CaseData, sources: list[str]
) -> list[tuple[datetime | None, int | None, str | None]]:
    """(time, length, direction) of every call on the sources whose only side set is one of the
    phone's own accounts: the other side (a withheld number) may be anyone."""
    return [
        (data.time(sid, ts), dur, direction)
        for sid, ts, dur, direction in data.conn.execute(
            "SELECT c.source_id, c.ts_utc, c.duration_s, c.direction FROM calls c JOIN accounts a"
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


def _fits(data: CaseData, row: Row, length: tuple[int, int]) -> bool:
    return length_fits(data, row.id, row.duration_s, length)


def _lasted(data: CaseData, row: Row) -> str:
    return "two different lengths" if writes_two_lengths(data, row.id) else f"{row.duration_s} s"

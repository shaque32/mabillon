"""Time-zone check: did the record happen inside the claimed window?

Windows arrive resolved to UTC, so the comparison is exact. The detail shows each record in
its phone's own zone (devices.timezone) next to the time the report printed. A report can
print UTC+0 for a phone set to New York, and reading that printed date is the classic mistake
this check exists to catch.
"""

from __future__ import annotations

from core.audit.checks._common import (
    CALL_CHANNEL,
    TEXT_MATCH,
    CaseData,
    Row,
    calls_for_accounts,
    channel_maybe,
    channel_ok,
    form_accounts,
    in_window,
    incomplete,
    involves_all,
    local_str,
    messages_with_text,
    owners_calls,
    owners_messages,
    parties,
    sentence_aligned,
    sentences,
    window_str,
    zone_notes,
)
from core.audit.checks.base import TemplateCheck
from core.contracts import AssumptionParams, CheckOutcome, CheckResult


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
    same terms."""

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
    # 1.5.0: one North American number written two ways on phone apps is one party's
    # (`number_of`, `_fold_numbers`); a recipient that writes the sender's own number is
    # no receiver (`_receivers`, import check 2026-12-16 F1).
    version = "1.5.0"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        if p.window is None:
            raise ValueError("the time check needs a window")
        sources = data.sources_for(p.device_ids)
        found = parties(data, p)
        party_ids = [data.account_ids(x.keys) for x in found]
        by_text = bool(p.quoted_text)
        if by_text:
            rows = messages_with_text(data, p.quoted_text or "")
            what = f"messages containing {p.quoted_text!r} ({TEXT_MATCH})"
        else:
            rows = calls_for_accounts(data, set().union(*party_ids))
            what = "calls"
            if p.duration_s is not None:
                lo, hi = p.duration_s
                # A call with no recorded duration never matches a stated duration.
                rows = [r for r in rows if r.duration_s is not None and lo <= r.duration_s <= hi]
                what += f" lasting {lo} to {hi} s"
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
        ]
        # A message with the words on an account that may write a party's number in a
        # spelling the checks do not fold (`other_forms`) may be the one described too, so it
        # keeps the check from failing (Claude review on #323). Read over the rows with the
        # words before the party filter, as such an account is no party's.
        if by_text and found:
            forms = form_accounts(data, found, party_ids)
            held = {r.id for r in unplaced}
            unplaced += [r for r in rows_before if r.accounts & forms and r.id not in held]
        # first letter only: str.capitalize() lowercased the claim's quote and the parties
        # (fidelity validation on #287)
        lead = what[:1].upper() + what[1:]
        searched = f"{lead} in {', '.join(sources)}; window {window_str(p.window)}."
        notes = [n for x in found for n in x.notes] + zone_notes(data, p.window, sources)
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
                    f"{len(unplaced)} messages with the words name no sender or no receiver, or"
                    " a spelling of a party's number the checks do not read as the same number,"
                    f" so one may be the message described: {', '.join(r.id for r in unplaced)}"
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

"""Weekday check: which date does a weekday named in a message point to?

"lets meet monday" sent on Friday March 6 points to Monday March 9, counted forward from the
send date in the phone's own zone. The check passes when every copy of the message points to
the claimed day. Language is loose ("monday" can mean the one after), so anything else is
inconclusive, never a fail: a different reading is the model's and the expert's question.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.audit.checks._common import (
    CaseData,
    channel_maybe,
    channel_ok,
    form_accounts,
    incomplete,
    involves_all,
    local_str,
    messages_with_text,
    none_found,
    not_shown_as_sent,
    parties,
    sentences,
    text_match,
    two_texts,
    why_unplaced,
)
from core.audit.checks.base import TemplateCheck
from core.contracts import AssumptionParams, CheckOutcome, CheckResult

WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_NAME = re.compile(r"\b(" + "|".join(WEEKDAYS) + r")\b", re.IGNORECASE)
_QUALIFIED = re.compile(
    r"\b(next|this|last|coming|following|every)\s+(" + "|".join(WEEKDAYS) + r")\b", re.IGNORECASE
)


class WeekdayCheck(TemplateCheck):
    name = "weekday"
    # 1.0.2: curly quotes and runs of spaces fold (TEXT_MATCH). 1.0.3: a message with the words
    # that names no sender or no receiver keeps it from passing (Greptile on #264). 1.1.0: a
    # message that may be on the service named (`channel_maybe`: no stored service, or one an
    # iOS "SMS" gave) is read too, so one pointing to another day holds the check open, and a
    # service channel is matched as `channel_ok` reads it from contracts 0.10.0 (Grok on #289).
    # 1.1.1: a pass needs a message certain to be on the channel; one that only may be never
    # makes it pass alone (Grok round 2 on #289).
    # 1.2.0: a copy on an account that may write a party's number in another spelling or form
    # may be the message meant (`form_accounts`); no two spellings are read as one party's. A
    # row whose recipient writes the sender's number in another spelling keeps no receiver
    # (`_sides`, import check 2026-12-16 F1).
    # 1.2.1: wording only: held messages are named each with its own reason, and the weekday
    # is quoted as the words write it
    # (fidelity check, 2026-12-22).
    # 1.2.2: wording only: a time LEAPP holds as a bare number is named beside it, "(printed
    # 1706799845 (UTC epoch seconds))" (`local_str`, #392).
    # 1.2.3: a source's "Mms" may be RCS too, and only a LEAPP source tells the phone's
    # services apart (`_common.py`).
    # 1.2.4: a Skype id is one id with and without Skype's own "8:" before it (`norm_identifier`).
    # 1.2.5: a record that holds two different texts leaves the day open (`two_texts`).
    # 1.2.6: a date outside 1990 to the import day plus two days is no usable time
    # (core/usable_time.py).
    # 1.2.7: a sent MMS with the words that names another receiver, where its source may leave out
    # others, keeps it from passing (`CaseData.more_receivers`).
    # A message its source does not show as sent leaves the day open (`CaseData.not_sent`).
    # 1.2.8: a phone whose stated zone names a folder of zones ("America") has no zone code reads,
    # where it stopped the audit (`tz_for`).
    # 1.2.9: a claim's "text message" reads any phone message service on the app (`any_service`),
    # and a quote of emoji alone is looked for (quote check 1.2.2).
    # 1.2.11: where a name the claim writes may be on another account too, by a saved contact or in
    # other letters, the answer stands only if that account gives the same (`Party.also`).
    # 1.2.12: the quoted words cut no number and no word short ("need 2" in "need 2.5", "I can" in
    # "I can't"), and every shape of quote mark is one (`holds_quote`).
    version = "1.2.12"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        if p.window is None or not p.quoted_text:
            raise ValueError("the weekday check needs quoted_text and a window")
        sources = data.sources_for(p.device_ids)
        found = parties(data, p)
        party_ids = [data.account_ids(x.keys) for x in found]
        text = p.quoted_text
        searched = (
            f"Messages containing {text!r} ({text_match(text)}) in {', '.join(sources)}; the "
            "weekday it names, counted forward from the send date on the phone, against "
            f'"{p.window.raw}".'
        )
        notes = [n for x in found for n in x.notes]

        def inconclusive(why: str | list[str], ids: tuple[str, ...] = ()) -> CheckResult:
            return self.done(
                assumption_id, CheckOutcome.INCONCLUSIVE, searched, sentences(why, notes), ids,
                sources,
            )  # fmt: skip

        try:
            zone = ZoneInfo(p.window.tz)
        except (ZoneInfoNotFoundError, ValueError):
            return inconclusive(f"The window's zone {p.window.tz!r} is unknown")
        first = p.window.start_utc.astimezone(zone).date()
        last = p.window.end_utc.astimezone(zone).date()
        if first != last:
            return inconclusive("The claimed window is not a single day")
        names = {m.lower() for m in _NAME.findall(text)}
        if len(names) != 1:
            return inconclusive("The quoted words must name exactly one weekday")
        if _QUALIFIED.search(text):
            return inconclusive(
                "The weekday is qualified (next, this, last...), so the date is open"
            )
        (weekday,) = names
        written = _NAME.findall(text)[0]  # the quote's own spelling, for the line that quotes it
        target = WEEKDAYS.index(weekday)

        rows = [
            r
            for r in messages_with_text(data, text)
            if r.source_id in sources
            and (channel_ok(r, p.channels) or channel_maybe(r, p.channels))
        ]
        everyone = set().union(*party_ids) if party_ids else set()
        unplaced = [
            r
            for r in rows
            if party_ids
            # its source may leave out a receiver of a sent MMS
            and (incomplete(r) or (r.more_receivers and not involves_all(r, party_ids)))
            # With one party named, a message from anyone may be to that party (CodeRabbit on
            # #264); with two, a known sender must be one of them.
            and (len(party_ids) == 1 or r.sender is None or r.sender in everyone)
        ]
        # a copy on an account that may write a party's number in another spelling or form
        # may be the message meant (Claude review on #323)
        forms = form_accounts(data, found, party_ids)
        seen = {r.id for r in unplaced}
        unplaced += [r for r in rows if r.accounts & forms and r.id not in seen]
        if unplaced:
            # A LEAPP chat names a sender only: such a message may be the one meant, on
            # another day.
            return inconclusive(
                why_unplaced(
                    data,
                    unplaced,
                    forms,
                    party_ids,
                    "messages with the words",
                    "one may be the message meant",
                    "name no sender or no receiver",
                ),
                tuple(r.id for r in unplaced),
            )
        rows = [r for r in rows if not party_ids or involves_all(r, party_ids)]
        if not rows:
            return inconclusive(
                f"{none_found(p.quoted_text)}. Not found does not mean the message was never sent"
            )

        if held := [r for r in rows if r.id in data.not_sent]:
            return inconclusive([not_shown_as_sent(r) for r in held], tuple(r.id for r in held))
        if torn := [r for r in rows if two_texts(r)]:
            return inconclusive([str(two_texts(r)) for r in torn], tuple(r.id for r in torn))

        lines, resolved = [], set()
        for r in rows:
            tz = data.tz_for(r.source_id)
            if r.ts_utc is None or tz is None:
                return inconclusive(f"{r.id} has no usable time or phone zone", (r.id,))
            sent = r.ts_utc.astimezone(tz).date()
            if sent.weekday() == target:
                return inconclusive(
                    f"{r.id} was sent on a {weekday.capitalize()} itself, so the day is open",
                    (r.id,),
                )
            day = _forward(sent, target)
            resolved.add(day)
            lines.append(
                f"{r.id} sent {local_str(data, r)}, a {sent:%A}: '{written}' is {day:%A %Y-%m-%d}"
            )
        ids = [r.id for r in rows]
        if resolved == {first} and not any(channel_ok(r, p.channels) for r in rows):
            lines.append(
                "That is the claimed day, but none of these is certain to have gone by "
                f"{' or '.join(p.channels)}"
            )
            return self.done(
                assumption_id, CheckOutcome.INCONCLUSIVE, searched, sentences(lines, notes), ids,
                sources,
            )  # fmt: skip
        if resolved == {first}:
            lines.append(f"That is the claimed day, {first:%A %Y-%m-%d}")
            return self.done(
                assumption_id, CheckOutcome.PASS, searched, sentences(lines, notes), ids, sources
            )
        lines.append(
            f"The claimed day is {first:%A %Y-%m-%d}; another reading is a question of meaning"
        )
        return self.done(
            assumption_id, CheckOutcome.INCONCLUSIVE, searched, sentences(lines, notes), ids,
            sources,
        )  # fmt: skip


def _forward(sent: date, target: int) -> date:
    return sent + timedelta(days=(target - sent.weekday()) % 7)

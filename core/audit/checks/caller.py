"""Caller check: who placed one call, read from the direction the phone's call log records."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from core.audit.checks._common import (
    CALL_CHANNEL,
    SIDELESS_SHOWN,
    CaseData,
    Party,
    Row,
    _sides,
    calls_for_accounts,
    calls_with_no_side,
    form_lines,
    in_window,
    involves_all,
    keep_rows,
    length_fits,
    local_str,
    may_be_same_line,
    naming_both,
    other_form_rows,
    parties,
    phone_side,
    sentences,
    side_forms,
    window_str,
    writes_two_lengths,
    zone_notes,
)
from core.audit.checks._elsewhere import (
    call_line,
    calls_elsewhere,
    far_from,
    names_no_app,
    on_apps,
)
from core.audit.checks.base import TemplateCheck
from core.audit.checks.count import DUPLICATE_S, _sending_side
from core.audit.checks.timing import _untied_calls
from core.contracts import AssumptionParams, CheckOutcome, CheckResult, TimeWindow

LONGEST_S = 86_400  # any length: the claim states none
_PLACED_BY_PHONE = frozenset({"outgoing"})
_PLACED_BY_OTHER = frozenset({"incoming", "missed"})
_ABOUT_RE = re.compile(r"\b(?:about|approximately|around)\b", re.IGNORECASE)
_CLOCK_RE = re.compile(
    r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b|\b(?:noon|midnight)\b", re.IGNORECASE
)


class CallerCheck(TemplateCheck):
    """A call log records each call's direction from the phone that holds it: 'outgoing' means
    the phone's side placed it, 'incoming' or 'missed' that the other side did. The phone's
    side is the party an expert-confirmed device_owner stipulation makes that phone's owner;
    the other side is the other party, matched by account identifier.

    The calls tested are those between the two sides inside the window (and of the stated
    length, if any), on the apps named beside 'call'. Pass only when every one of them agrees
    with the claimed caller. Fail only when every one was placed by the other side, each
    logged plainly as 'incoming' or 'outgoing': calls are picked by their parties and time, not
    their content, so a call the log does not hold is not seen, and the detail says so. A
    direction 'unknown', a row whose parties sit on the wrong side for its direction, a call
    with no usable time, a phone with no one confirmed owner among the parties, calls both
    ways in the window, or a call on the phone in the window that names neither side or only
    the phone's own side, or, on a phone no party owns, sets only one party's side (it may be
    this call with its other side left off) leave it inconclusive. A 'missed' row agrees with
    a claim that the other side called and is never a fail on its own. The check speaks about
    the phone and its accounts; whether a person placed the call by hand is a separate question.
    """

    name = "caller"
    # 1.0.1: a call that names neither side in the window holds it open (overseer, 2026-12-15),
    # and so does a call that names only the phone's own side (import check, 2026-12-16), or,
    # on a phone no party owns, only one party's side (Claude duet on 6fe478e).
    # 1.1.0: a call on an account that may write a party's number in another spelling or form
    # holds it open (`other_form_rows`); no two spellings are read as one party's. A call that
    # may name one line twice, in two spellings, holds it open and is named (`_sides`; Claude
    # duet on 8262f6d, overseer on 60b09be).
    # 1.1.1: wording only: the line on another spelling of a number names the spellings on
    # its calls, those of a call that may name one line twice too
    # (fidelity check, 2026-12-22).
    # 1.1.2: wording only: a time LEAPP holds as a bare number is named beside it, "(printed
    # 1706799845 (UTC epoch seconds))" (`local_str`, #392).
    # 1.2.0: a claim that states its minute passes on the call that began in it, when that call
    # was placed as claimed; placed the other way, it is named and the check stays open (Arsh,
    # 2026-12-24). Calls held since 1.1.0 (another spelling, one line named twice) count among
    # the others.
    # 1.2.1: a call with a number nobody is linked to, which the claimed caller may have placed,
    # holds a fail open.
    # 1.2.2: a Skype id is one id with and without Skype's own "8:" before it (`norm_identifier`).
    # 1.2.3: "on or about March 13" passes on that day or stays open, never fails (`about_a_day`).
    # 1.2.4: a call that writes two different lengths, both above 0, was answered (`length_fits`);
    # beside any other length the line says that it writes two. A call stored with no side for what
    # it writes twice holds the check open where it names both (`naming_both`).
    # 1.2.5: a date outside 1990 to the import day plus two days is no usable time
    # (core/usable_time.py).
    # 1.2.7: a phone whose stated zone names a folder of zones ("America") has no zone code reads,
    # where it stopped the audit (`tz_for`). Words that leave room for the time ("shortly after 9
    # p.m.", "at midnight on March 12") hold a fail open where another reading passes
    # (`base._loose_time`).
    # 1.2.8: when the claim names no app, a call with that person on any app is read before the
    # check settles; a call another phone's log holds keeps a fail away (`_elsewhere.py`); and
    # an account the export shows by name only is that one account, never every account shown so
    # (`account_key`), and one with two confirmed users never settles which of them it was
    # (`_shared_accounts`). A party written by a name the export shows is read as the time check
    # reads it (`by_a_name`).
    # 1.2.9: as the time check 1.6.12: a time called approximate, and a round call length.
    # 1.2.10: where a name the claim writes may be on another account too, by a saved contact or in
    # other letters, the answer stands only if that account gives the same (`Party.also`).
    version = "1.2.10"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        return self._read(assumption_id, p, data)[0]

    def other_way(
        self, p: AssumptionParams, data: CaseData
    ) -> tuple[list[str], list[str], list[str]] | None:
        """The call that began in the minute the claim states and was placed by the other side
        (its rows, when the phone and an app both log it), with the calls in the window placed
        as claimed, and those that may be between them and do not say who placed them; None when
        there is no such call.
        Its near miss is `nearest_record`'s to store, for an expert to confirm."""
        return self._read("", p, data)[1]

    def _read(
        self, assumption_id: str, p: AssumptionParams, data: CaseData
    ) -> tuple[CheckResult, tuple[list[str], list[str], list[str]] | None]:
        if p.window is None:
            raise ValueError("the caller check needs a window")
        sources = data.sources_for(p.device_ids)
        found = parties(data, p)
        apps = {c.strip().lower() for c in p.channels} - {CALL_CHANNEL}
        on = on_apps(apps)
        lasting = f" lasting {p.duration_s[0]} to {p.duration_s[1]} s" if p.duration_s else ""
        side = _sending_side(p, found[0], found[1]) if len(found) == 2 else None
        searched = (
            f"Calls on {on}{lasting} between "
            f"{' and '.join(x.describe() for x in found)} in {', '.join(sources) or 'no source'}"
            f"; window {window_str(p.window)}; expected caller "
            f"{side.label if side else 'not one side'}."
        )
        notes = [n for x in found for n in x.notes] + zone_notes(data, p.window, sources)

        def inconclusive(why: str) -> tuple[CheckResult, None]:
            open_result = self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(why, notes),
                [],
                sources,
            )
            return open_result, None

        if side is None:
            return inconclusive("Cannot read a caller: the assumption does not name one side")
        a, b = found
        pids = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
        ids = [data.account_ids(a.keys), data.account_ids(b.keys)]
        if not ids[0] or not ids[1]:
            return inconclusive("Cannot read a caller: a side has no accounts in the data")
        if ids[0] & ids[1]:
            return inconclusive(
                "Cannot read a caller: the two sides share an account, so which side placed a "
                "call is not known"
            )

        rows = _calls(data, ids[0] | ids[1])
        minute = _stated_minute(p.window)
        when_at: dict[str, datetime | None] = {}
        wanted_devices = set(p.device_ids)
        agree: list[str] = []
        against: list[str] = []
        unread: list[str] = []
        lines: list[str] = []
        times: list[tuple[datetime, str]] = []
        own_only: list[str] = []
        one_side: list[str] = []
        twice: list[str] = []
        other_length: list[str] = []
        for r in rows:
            if r["source_id"] not in sources:
                continue
            if wanted_devices and r["device_id"] not in wanted_devices:
                continue
            if apps and r["app"].strip().lower() not in apps:
                continue
            fits = p.duration_s is None or length_fits(data, r["id"], r["duration_s"], p.duration_s)
            no_length = not fits and r["duration_s"] is None
            wrong_length = not fits and not no_length
            phone_at = phone_side(data, r["device_id"], pids)
            ts = r["ts"]
            when_at[r["id"]] = ts
            if r["twice"]:
                # a call that names one line twice: who was on it is not known (`_sides`)
                if wrong_length:
                    continue
                if ts is None or in_window(ts, p.window):
                    twice.append(r["id"])
                continue
            # the other side's accounts must sit on the row for it to be a call between them
            if phone_at is not None:
                other_ids = ids[1 - phone_at]
                if not ({r["from"], r["to"]} & other_ids):
                    # A row that names only the phone's own side (a UFDR outgoing call with no
                    # caller and the owner as callee) may be this call with its other side
                    # left off, or one placed the other way (import check, 2026-12-16).
                    if (
                        not wrong_length
                        and _own_side_only(data, r, ids[phone_at])
                        and (ts is None or in_window(ts, p.window))
                    ):
                        own_only.append(r["id"])
                    continue
            elif not ({r["from"], r["to"]} & ids[0] and {r["from"], r["to"]} & ids[1]):
                # With neither side the phone's, only a row both sides are on is a call between
                # them. A row that sets one side only, and names only one party's accounts, may
                # be this call with its other side left off (Claude duet on 6fe478e).
                if (
                    not wrong_length
                    and _one_party_only(r, ids)
                    and (ts is None or in_window(ts, p.window))
                ):
                    one_side.append(r["id"])
                continue
            when = local_str(data, r["row"])
            if ts is not None and not in_window(ts, p.window):
                continue
            if wrong_length:
                if ts is not None:
                    other_length.append(f"{r['id']} at {when}, {r['duration_s']} s")
                continue
            if ts is None:
                unread.append(r["id"])
                lines.append(f"{r['id']} has no usable time ({when}), so it may be this call")
                continue
            times.append((ts, r["id"]))
            if no_length:
                # a call of unknown length may be the claimed one, so it never lets a fail stand
                unread.append(r["id"])
                two = writes_two_lengths(data, r["id"])
                has = "two different lengths" if two else "no recorded length"
                lines.append(f"{r['id']} at {when} has {has}, so it may be this call")
                continue
            if phone_at is None:
                unread.append(r["id"])
                lines.append(
                    f"{r['id']} at {when} is on {r['device_id'] or 'no device'}, which no "
                    "confirmed device_owner stipulation gives to exactly one of the sides"
                )
                continue
            placed = _placed_by(data, r, phone_at, ids[1 - phone_at])
            direction = r["direction"]
            if placed is None:
                unread.append(r["id"])
                lines.append(
                    f"{r['id']} at {when} is logged {direction!r}"
                    + (
                        ", so the log does not say who placed it"
                        if direction not in _PLACED_BY_PHONE | _PLACED_BY_OTHER
                        else ", but its accounts sit on the wrong side for that, so who placed"
                        " it is not read"
                    )
                )
                continue
            caller = found[placed]
            lines.append(f"{r['id']} at {when} is logged {direction!r}: {caller.label} placed it")
            if caller is side:
                agree.append(r["id"])
            elif direction == "missed":
                # 'missed' is an incoming call in the call logs this reads, but a fail rests
                # only on the plain words 'incoming' and 'outgoing'
                unread.append(r["id"])
            else:
                against.append(r["id"])
        # A claim that names no app is searched on the phone's call log, and one about one phone on
        # that phone: a call between the two on another app is read beside the log's, and one in
        # another phone's log that the claimed caller may have placed holds a fail open.
        labels = (a.label, b.label)
        at = found.index(side)
        read = {*agree, *against, *unread, *own_only, *one_side, *twice}
        others = [
            c
            for c in calls_elsewhere(
                data, p, (a.keys, b.keys), (ids[0], ids[1]), sources, apps, p.window, skip=read
            )
            if (
                p.duration_s is None
                or c.row.duration_s is None
                or p.duration_s[0] <= c.row.duration_s <= p.duration_s[1]
            )
        ]
        beside = [
            c for c in others if names_no_app(apps) and c.row.source_id in sources and not c.lacks
        ]
        far = [c for c in others if c not in beside and c.placed in (None, at)]
        logged_here = bool(agree or against or unread)
        if beside:
            lines.append(
                "The claim names no app, and these calls on other apps are or may be between them: "
                + "; ".join(call_line(data, c, labels) for c in beside[:SIDELESS_SHOWN])
                + (f"; and {len(beside) - SIDELESS_SHOWN} more" if beside[SIDELESS_SHOWN:] else "")
            )
        for c in beside:
            when_at[c.row.id] = c.row.ts_utc
            fits = p.duration_s is None or length_fits(
                data, c.row.id, c.row.duration_s, p.duration_s
            )
            if not logged_here or c.placed is None or c.row.ts_utc is None:
                unread.append(c.row.id)
            elif c.placed != at and not c.between:
                continue  # maybe theirs, and not placed by the caller the claim names if so
            elif not fits:
                unread.append(c.row.id)  # no known length, as for the log's own rows above
            elif c.placed == at and c.between:
                agree.append(c.row.id)
            elif c.direction == "missed" or not c.between:
                unread.append(c.row.id)
            else:
                against.append(c.row.id)
        # A call that names neither side (an Android voicemail row) may be this call or one
        # placed the other way: it holds a pass and a fail open (overseer, 2026-12-15).
        both = naming_both(data, (a.keys, b.keys), (ids[0], ids[1]))
        no_side = calls_with_no_side(data, sources, wanted_devices, pids, also=both)
        when_at |= {r.id: r.ts_utc for r in no_side}
        sideless = [
            r.id
            for r in no_side
            # the phone's own call log ("unknown") too: LEAPP stores another app's call placed
            # through telecom there, with no sides (Claude duet on 9d1718d)
            if (not apps or r.app.strip().lower() in apps | {"unknown"})
            and (
                p.duration_s is None
                or r.duration_s is None
                or p.duration_s[0] <= r.duration_s <= p.duration_s[1]
            )
            and (r.ts_utc is None or in_window(r.ts_utc, p.window))
        ]
        if sideless:
            unread += sideless[:SIDELESS_SHOWN]
            shown = ", ".join(sideless[:SIDELESS_SHOWN])
            more = (
                f" and {len(sideless) - SIDELESS_SHOWN} more"
                if len(sideless) > SIDELESS_SHOWN
                else ""
            )
            lines.append(
                f"{len(sideless)} calls in the window or with no usable time name neither side "
                f"(no account is stored on either side of the row, though the source row may "
                f"state a number), so any of them may be this call or one placed the "
                f"other way: {shown}{more}"
            )
        if twice:
            unread += twice[:SIDELESS_SHOWN]
            more = f" and {len(twice) - SIDELESS_SHOWN} more" if len(twice) > SIDELESS_SHOWN else ""
            lines.append(
                f"{len(twice)} calls in the window or with no usable time may name one phone "
                "line twice, in two spellings, so who was on them is not known and any of them "
                "may be this call or one placed the other way: "
                f"{', '.join(twice[:SIDELESS_SHOWN])}{more}"
            )
        if own_only:
            unread += own_only[:SIDELESS_SHOWN]
            more = (
                f" and {len(own_only) - SIDELESS_SHOWN} more"
                if len(own_only) > SIDELESS_SHOWN
                else ""
            )
            lines.append(
                f"{len(own_only)} calls in the window or with no usable time name only the "
                f"phone's own side, so any of them may be this call or one placed the other way:"
                f" {', '.join(own_only[:SIDELESS_SHOWN])}{more}"
            )
        if one_side:
            unread += one_side[:SIDELESS_SHOWN]
            more = (
                f" and {len(one_side) - SIDELESS_SHOWN} more"
                if len(one_side) > SIDELESS_SHOWN
                else ""
            )
            lines.append(
                f"{len(one_side)} calls in the window or with no usable time, on a phone no "
                "confirmed device_owner stipulation gives to one of the sides, set only one "
                "side and name only one party's accounts, so any of them may be this call or "
                f"one placed the other way: {', '.join(one_side[:SIDELESS_SHOWN])}{more}"
            )
        # A party's number in another spelling or form ("+1" or not, "5550102", "tel:+1...", a
        # chat app id, "+44 ..."): such a call may be one between them, placed either way, so it
        # holds a pass and a fail open and is named (Grok review on ff75ce0).
        form_rows, _ = other_form_rows(
            data,
            (a.keys, b.keys),
            (ids[0], ids[1]),
            sources,
            sorted(apps) or [CALL_CHANNEL],
            p.window,
            messages=False,
            skip=[*agree, *against, *unread, *own_only, *one_side, *twice],
        )
        held = [
            r
            for r in form_rows
            if p.duration_s is None
            or r.duration_s is None
            or p.duration_s[0] <= r.duration_s <= p.duration_s[1]
        ]
        held_forms = [r.id for r in held]
        when_at |= {r.id: r.ts_utc for r in held}
        # A call both sides are on was read above unless it is on another phone than the claim's:
        # said so, or the verdict line would deny it (Claude review on #372).
        elsewhere = [r for r in held if involves_all(r, ids)]
        if elsewhere:
            lines.append(
                f"{len(elsewhere)} calls between them in the window or with no usable time are on "
                "a phone the claim does not name, and the two numbers are written so like each "
                f"other that the check does not rule them out: {', '.join(r.id for r in elsewhere)}"
            )
        if held_forms:
            unread += held_forms
            spelled = side_forms(data, (a.keys, b.keys), (ids[0], ids[1]))
            lines += form_lines(
                data,
                [r for r in held if not involves_all(r, ids)],
                spelled[0] | spelled[1],
                (ids[0], ids[1]),
                "calls in the window or with no usable time",
                "any of them may be this call or one placed the other way",
            )
        if far and against and not agree and not unread:
            unread += [c.row.id for c in far[:SIDELESS_SHOWN]]
            when_at |= {c.row.id: c.row.ts_utc for c in far}
            lines.append(
                f"{far_from(far, sources)} is or may be between them, so it may be this call: "
                + "; ".join(call_line(data, c, labels) for c in far[:SIDELESS_SHOWN])
            )
        # only calls naming neither side, or only one side, or a form of a number: no call
        # between them was found (Claude review on #308)
        only_sideless = (
            bool(sideless or own_only or one_side or held_forms or twice)
            and not agree
            and not against
            and set(unread)
            <= set(sideless) | set(own_only) | set(one_side) | set(held_forms) | set(twice)
        )
        record_ids = [*agree, *against, *unread]
        # The claim states its minute ("about 11:54 a.m."), and calls went both ways in the
        # window. A call placed as claimed in that minute settles it. One placed the other way
        # does not: another call in the window, placed as claimed, fits "about 11:54" too, so the
        # check stays open and names it (nearest_record, for an expert to confirm).
        other_way = None
        if minute is not None and (agree or against) and (unread or (agree and against)):
            every = {
                *(*agree, *against, *unread, *sideless, *own_only, *one_side),
                *(*twice, *held_forms),  # all of them, not only the first few `unread` shows
            }
            named = _in_the_minute(minute, {i: when_at[i] for i in every})
            shown = ", ".join(sorted(named or ()))
            # someone else's call, or one of another length, may have begun then too
            clock = f"{minute.astimezone(ZoneInfo(p.window.tz)):%H:%M}"
            of_length = "of that length " if p.duration_s is not None else ""
            if named and named <= set(agree):
                rest = len(every - named)
                agree, against, unread = sorted(named), [], []
                record_ids = [*agree]
                lines.append(
                    f"The claim states {clock}. Of the calls {of_length}that are or may be "
                    f"between them, only {shown} began in that minute and none in the minute "
                    f"before or after it, so {rest} other call(s) in the window are not the one "
                    "the claim names"
                )
            elif named and named <= set(against):
                lines.append(
                    f"The claim states {clock}. {shown} began in that minute, placed by the "
                    "other side"
                )
                unsettled = every - named - set(agree) - set(against)
                other_way = (sorted(named), list(agree), sorted(unsettled))
        if not record_ids:
            where = f" on {on}" if apps else ""
            return inconclusive(
                f"No call of that length between them{where} in the window; the calls there "
                f"lasted another time: {'; '.join(other_length)}. Not found does not mean it did"
                " not happen"
                if other_length
                else f"No call between them{where} in the window. Not found does not mean it did"
                " not happen"
            )
        twins = _twins(times)
        if twins:
            lines.append(
                f"Rows {'; '.join(f'{x} and {y}' for x, y in twins)} are within {DUPLICATE_S} "
                "seconds of each other, so they may be one call stored twice"
            )
        # A call with a number no confirmed link ties to anyone may be the claim's call, as the
        # time check reads it (`_untied_calls`; Arsh, 2026-12-21): it holds a fail open, unless
        # the log shows the other side placed it too.
        untied = []
        if against and not agree and not unread:
            mine = [r for r in calls_for_accounts(data, ids[0] | ids[1]) if r.id in against]
            length = p.duration_s or (0, LONGEST_S)
            untied = [
                r
                for r, why in _untied_calls(data, p, mine, ids, p.window, length, sources, apps)
                if why is None and _may_have_placed(data, side, r)
            ]
        if untied:
            unread = sorted(r.id for r in untied)
            record_ids = [*record_ids, *unread]
            lines.append(
                f"No confirmed link ties the other side of {', '.join(unread)} to anyone, so it "
                "may be the claim's call"
            )
        if agree and not against and not unread:
            outcome, verdict = CheckOutcome.PASS, f"Every such call was placed by {side.label}"
        elif against and not agree and not unread:
            outcome = CheckOutcome.FAIL
            named_app = f" on {on}" if apps and not names_no_app(apps) else ""
            verdict = (
                f"No such call was placed by {side.label}: every call between them{named_app} in "
                "the window was placed by the other side. A call the log does not hold is not seen"
            )
        else:
            outcome = CheckOutcome.INCONCLUSIVE
            verdict = (
                ("On the phone the claim names, no" if elsewhere else "No")
                + " call between them in the window names both sides. Not found does not mean it"
                " did not happen"
                if only_sideless
                else "This one call does not settle who placed the call the claim means"
                if len(set(record_ids)) == 1
                else "These calls do not settle who placed the call the claim means"
                if (beside or far) and not (agree and against)
                else "The calls in the window do not all say the same caller, or some do not say"
                " who placed them"
            )
        done = self.done(
            assumption_id, outcome, searched, sentences(lines, verdict, notes), record_ids, sources
        )
        return done, other_way


def _stated_minute(w: TimeWindow) -> datetime | None:
    """The one minute an approximate time states ("at about 11:54 a.m."), in UTC: the middle of
    the window built around it, read on the claim's own clock. None when the words state no single
    time of day with "about", or a minute that ends in 0 or 5, which may be rounded further than
    a minute."""
    clocks = list(_CLOCK_RE.finditer(w.raw))
    if len(clocks) != 1 or clocks[0].group(2) is None or not _ABOUT_RE.search(w.raw):
        return None
    m = clocks[0]
    # added up in UTC: on a local clock, adding a second to the second 1:54 a.m. of the night the
    # clocks go back gives the first one
    at = w.start_utc + (w.end_utc - w.start_utc) / 2 + timedelta(seconds=1)
    at = at.replace(second=0, microsecond=0)
    t = at.astimezone(ZoneInfo(w.tz))
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    if (t.hour, t.minute) != (hour, int(m.group(2))) or t.minute % 5 == 0:
        return None
    return at


def _in_the_minute(minute: datetime, times: dict[str, datetime | None]) -> set[str] | None:
    """The calls that began in the stated minute, when some did and every other one began more
    than a minute away from it: outside the minute before and the minute after, so a time
    rounded up or down still names the same call. None otherwise, or with an undated call."""
    if any(t is None for t in times.values()):
        return None
    one = timedelta(minutes=1)
    near = {i for i, t in times.items() if t is not None and minute - one <= t < minute + 2 * one}
    named = {i for i in near if minute <= times[i] < minute + one}  # type: ignore[operator]
    return named if named and near == named else None


def _may_have_placed(data: CaseData, side: Party, r: Row) -> bool:
    """Whether the claimed caller may have placed this call: not when the log shows it was the
    phone's own and the caller is not the phone's, or the other way round."""
    if r.sender not in data.accounts:
        own = [data.accounts[x].is_owner for x in r.recipients if x in data.accounts]
        placed_by_phone = False if any(own) else None
    else:
        placed_by_phone = data.accounts[r.sender].is_owner
    phone = any(data.accounts[x].is_owner for x in data.account_ids(side.keys))
    return placed_by_phone is None or placed_by_phone == phone


def _calls(data: CaseData, account_ids: set[str]) -> list[dict[str, Any]]:
    """Calls with an account in the set on either side, with their device and direction."""
    kept = keep_rows(
        data, ("caller_calls", frozenset(account_ids)), lambda: _read_calls(data, account_ids)
    )
    return [dict(r) for r in kept]


def _read_calls(data: CaseData, account_ids: set[str]) -> list[dict[str, Any]]:
    ids = json.dumps(sorted(account_ids))
    out = []
    for cid, sid, dev, app, frm, to, direction, ts, raw, dur in data.conn.execute(
        "SELECT id, source_id, device_id, app, from_account_id, to_account_id, direction,"
        " ts_utc, ts_raw, duration_s FROM calls"
        " WHERE from_account_id IN (SELECT value FROM json_each(?))"
        " OR to_account_id IN (SELECT value FROM json_each(?)) ORDER BY id",
        (ids, ids),
    ):
        t = data.time(sid, ts)
        # a call that names one line twice reads with no side and holds (`_sides`, Claude
        # duet on 8262f6d, validation overseer on 60b09be)
        frm, tos, twice = _sides(data, frm, [to] if to else [])
        to = tos[0] if tos else None
        row = Row(cid, "call", sid, app, frm, (to,) if to else (), t, raw, None, dur)
        out.append({"id": cid, "source_id": sid, "device_id": dev, "app": app, "from": frm,
                    "to": to, "direction": direction, "ts": t, "duration_s": dur,
                    "row": row, "twice": twice})  # fmt: skip
    return out


def _own_side_only(data: CaseData, r: dict[str, Any], phone_ids: set[str]) -> bool:
    """True when every account the call row names is the phone's side: an own account of the
    phone it is on, another spelling of one (`may_be_same_line`), or an account of the party
    that owns it (`phone_ids`, such as a second number a confirmed link ties to the owner;
    Claude review on #308)."""
    named = {r["from"], r["to"]} - {None}
    lines = [a for a in data.accounts.values() if a.device_id == r["device_id"]]
    return bool(named) and all(
        a in phone_ids
        or (
            (acc := data.accounts.get(a)) is not None
            and (
                acc.device_id == r["device_id"]
                # another spelling of one of the phone's own lines (Claude duet on 8262f6d)
                or any(may_be_same_line(data, acc, line) for line in lines)
            )
        )
        for a in named
    )


def _one_party_only(r: dict[str, Any], ids: list[set[str]]) -> bool:
    """True when the call row sets exactly one of its two sides, and that account is one of
    the parties' (`ids[0]` or `ids[1]`): no third party is on it (Claude duet on 6fe478e)."""
    named = {r["from"], r["to"]} - {None}
    return len(named) == 1 and (named <= ids[0] or named <= ids[1])


def _placed_by(data: CaseData, r: dict[str, Any], phone_at: int, other_ids: set[str]) -> int | None:
    """The side that placed the call by the row's direction, when its accounts agree with it:
    on an outgoing call the other side is the one called and the phone's own account (if any)
    the caller, on an incoming or missed call the reverse. None otherwise."""
    own = {a.id for a in data.accounts.values() if a.device_id == r["device_id"]}
    frm, to = r["from"], r["to"]
    if r["direction"] in _PLACED_BY_PHONE:
        if to in other_ids and (frm is None or frm in own):
            return phone_at
    elif r["direction"] in _PLACED_BY_OTHER:
        if frm in other_ids and (to is None or to in own):
            return 1 - phone_at
    return None


def _twins(timed: list[tuple[datetime, str]]) -> list[tuple[str, str]]:
    """Pairs of tested rows DUPLICATE_S seconds apart or less: perhaps one call stored twice."""
    ordered = sorted(timed)
    out = []
    for i, (tx, x) in enumerate(ordered):
        for ty, y in ordered[i + 1 :]:
            if (ty - tx).total_seconds() > DUPLICATE_S:
                break
            out.append((x, y))
    return out

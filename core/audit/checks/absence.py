"""Coverage-aware absence check: was there contact between two parties in a window?

"Not found" never means "did not happen". Finding contact fails the assumption. Finding none
passes only when every searched source is a full extraction whose dated records span the
whole window; otherwise the result is inconclusive, and both outcomes state exactly what was
searched and what the sources could and could not show.
"""

from __future__ import annotations

from core.audit.checks._common import (
    CALL_CHANNEL,
    MAY_LEAVE_OUT,
    NO_WORDS,
    NOT_COPY,
    SERVICE_CHANNELS,
    SIDELESS_SHOWN,
    CaseData,
    Party,
    Row,
    calls_also_naming,
    calls_for_accounts,
    calls_with_no_side,
    channel_maybe,
    channel_ok,
    in_window,
    incomplete,
    incomplete_beside,
    involves_all,
    keep,
    kind_maybe,
    kind_ok,
    local_str,
    may_be_between,
    may_name_more,
    messages_for_accounts,
    naming_both,
    other_form_rows,
    owners_calls,
    parties,
    placed_by,
    read_apps_for,
    sentences,
    why_held,
    why_service,
    window_str,
    zone_notes,
)
from core.audit.checks._elsewhere import untied_cited, untied_line, untied_rows
from core.audit.checks.base import TemplateCheck
from core.contracts import (
    AssumptionParams,
    CallKind,
    CheckOutcome,
    CheckResult,
    Fidelity,
    TimeWindow,
)
from core.usable_time import usable_sql


class AbsenceCheck(TemplateCheck):
    name = "absence"
    # 1.1.0: a call on the phone that names only the other side is a call with the phone's
    # owner when the phone's one confirmed device_owner stipulation makes one party its owner,
    # as the time and caller checks read it (`owners_calls`): found, not left unplaced.
    # 1.2.0 (contracts 0.10.0): on a phone message service ('imessage', 'sms') a message stored
    # as that service is contact, and one that may be of it (no stored service, or an SMS for
    # an MMS) is left unplaced; calls keep only the side that placed them (`called_by`) and the
    # kinds named (`call_kinds`), and a call whose side or kind the source did not give is left
    # unplaced. The coverage of a service is its stored messages, not an app of that name.
    # 1.2.1: a call that names neither side holds it open (overseer, 2026-12-15; #308).
    # 1.3.0: rows on an account that may write a party's number in another spelling or form
    # hold it open (`other_form_rows`); no two spellings are read as one party's. A row that
    # may name one line twice, in two spellings, reads with no side and holds it open
    # (`_sides`, import check 2026-12-16 F1; Claude duet on 8262f6d; overseer on 60b09be).
    # 1.3.1: wording only: the lines about held rows name only numbers on those rows, and a
    # row between the two that may be on another service, or does not say its kind, is never
    # said to lack a party or a time (fidelity check, 2026-12-22).
    # 1.3.2: wording only: a time LEAPP holds as a bare number is named beside it, "(printed
    # 1706799845 (UTC epoch seconds))" (`local_str`, #392).
    # 1.3.3: a source's "Mms" may be RCS too, and only a LEAPP source tells the phone's
    # services apart (`_common.py`).
    # 1.3.4: a call whose stored direction does not bear out its stored sides does not say who
    # placed it (`_side_borne_out`).
    # 1.4.0: a call not shown answered leaves "no contact" open; it still ends "no calls"
    # (`_unanswered`; overseer, 2026-12-22).
    # 1.4.1: a Skype id is one id with and without Skype's own "8:" before it (`norm_identifier`).
    # 1.4.2: "on or about March 13" passes on that day or stays open, never fails (`about_a_day`).
    # 1.4.3: a call written with two different lengths, both above 0, was answered, though no
    # length of it is stored (`CaseData.two_lengths`). A record stored with no side for what it
    # writes twice holds it open where it names both (`naming_both`).
    # 1.4.4: a date outside 1990 to the import day plus two days is no usable time, and never
    # widens the span of a phone's records (core/usable_time.py).
    # 1.4.5: a message stored with no words and no attachment is never contact found; it leaves
    # the absence open. So does a sent MMS that names another receiver, where its source may
    # leave out others (`may_name_more`).
    # 1.4.6: a phone whose stated zone names a folder of zones ("America") has no zone code reads,
    # where it stopped the audit (`tz_for`). A vague time ("at midnight on March 12") holds the
    # result open where another reading of it gives the other one (`base._loose_time`).
    # 1.4.7: an account the export shows by name only is that one account, never every account
    # shown so (`account_key`), and one with two confirmed users never settles which of them it
    # was (`_shared_accounts`).
    # 1.4.8: a time the claim calls approximate holds a fail open where half an hour either way
    # changes the result (`base._about_a_time`).
    # 1.4.9: where a name the claim writes may be on another account too, by a saved contact or in
    # other letters, the answer stands only if that account gives the same (`Party.also`).
    # 1.4.11: contact between a party and an account no confirmed link ties to anyone may be with
    # the other party, so nothing is absent past it (`untied_rows`; Claude duet on #411). A
    # party given as a number or an id is that account alone.
    # 1.4.12: that other party may be the phone's own number, which its records leave blank, or a
    # number the phone's own may write another way ("2125550111"; merge lane on #422).
    # 1.4.13: a side a record leaves blank may be a number in another spelling also where the
    # phone's own line is the other party's (Grok on #425).
    version = "1.4.13"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        if p.window is None:
            raise ValueError("the absence check needs a window")
        sources = data.sources_for(p.device_ids)
        a, b = parties(data, p)
        a_ids, b_ids = data.account_ids(a.keys), data.account_ids(b.keys)
        on = ", ".join(p.channels) if p.channels else "every channel, calls included"
        # a call-only absence reads calls alone, on every app (Claude review on #287)
        calls_only = [c.strip().lower() for c in p.channels] == [CALL_CHANNEL]
        kinds = ", ".join(str(k) for k in p.call_kinds)
        of_kind = f" ({kinds} calls)" if kinds else ""
        what = (
            f"Calls on every app{of_kind}" if calls_only else f"Messages and calls on {on}{of_kind}"
        )
        searched = (
            f"{what} between {a.describe()} and {b.describe()} in "
            f"{', '.join(sources) or 'no sources'}; window {window_str(p.window)}."
        )
        notes = a.notes + b.notes + zone_notes(data, p.window, sources)
        if (p.called_by or p.call_kinds) and {c.strip().lower() for c in p.channels} != {
            CALL_CHANNEL
        }:
            # a side or a kind of call says nothing of messages, so the absence reads calls only
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    "A side or a kind of call is read only for an absence of calls alone", notes
                ),
                [],
                sources,
            )
        if not a_ids or not b_ids:
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    "A party has no accounts in the data, so contact can be neither found nor "
                    "ruled out",
                    notes,
                ),
                [],
                sources,
            )

        caller_ids: set[str] | None = None
        if p.called_by:
            side = _calling_side(p, a, b)
            if side is None or a_ids & b_ids:
                return self.done(
                    assumption_id,
                    CheckOutcome.INCONCLUSIVE,
                    searched,
                    sentences(
                        "Cannot read the side that placed a call: "
                        + (
                            "called_by is not exactly one side"
                            if side is None
                            else "the two sides share an account"
                        ),
                        notes,
                    ),
                    [],
                    sources,
                )
            caller_ids = a_ids if side is a else b_ids
            searched += f" Only calls {side.describe()} placed."

        everyone = a_ids | b_ids
        # records stored with no side whose import list names both
        both = naming_both(data, (a.keys, b.keys), (a_ids, b_ids), p.call_kinds)

        def read() -> tuple[list[Row], set[str], list[tuple[Row, bool, bool]], list[Row]]:
            """The rows read, the owner's calls among them, each row the window places (with
            whether it is only ever left unplaced, and whether it may not be of the kind named),
            and the timed rows that name both parties. None of it reads the window, so while
            reads are kept (`keep`) it is read once for every window and zone."""
            # a call-only absence reads call rows alone: a message whose app is named "Call" (a
            # UFDR source label) is no call (CodeRabbit on #287)
            rows: list[Row] = calls_for_accounts(data, everyone)
            if not calls_only:
                rows = messages_for_accounts(data, everyone) + rows
            # a message that may be on a service the channels name, but is not stored as it, is
            # read too: it can only be left unplaced, never found (`channel_maybe`)
            rows = [
                r
                for r in rows
                if r.source_id in sources
                and (channel_ok(r, p.channels) or channel_maybe(r, p.channels))
            ]
            owner_rows = owners_calls(data, p, rows, [a_ids, b_ids])

            def maybe(r: Row) -> bool:
                """A row that may be contact of the kind the claim names but does not say so: a
                message with no words and no attachment, or not stored as the service named, or a
                call whose kind or calling side
                the source did not give. Such a row with both sides on it is left unplaced."""
                if r.kind == "message":
                    return r.no_words or channel_maybe(r, p.channels)
                return kind_maybe(r, p.call_kinds) or (
                    caller_ids is not None and placed_by(r, caller_ids, owner_rows) is None
                )

            def excluded(r: Row) -> bool:
                """A call of another kind than those named, or one the other side placed."""
                return r.kind == "call" and (
                    (not kind_ok(r, p.call_kinds) and not kind_maybe(r, p.call_kinds))
                    or (caller_ids is not None and placed_by(r, caller_ids, owner_rows) is False)
                )

            # A message in a chat with a party that names neither side, such as the phone's own
            # message in a LEAPP chat (Greptile on #264): it may be contact too.
            seen = {r.id for r in rows}
            rows += [
                r
                for r in incomplete_beside(data, everyone, also=both)
                if r.id not in seen
                and r.source_id in sources
                and (channel_ok(r, p.channels) or channel_maybe(r, p.channels))
                and (not calls_only or r.kind == "call")
            ]
            placed: list[tuple[Row, bool, bool]] = []  # (row, only unplaced, may not be of kind)
            for r in rows:
                if excluded(r):
                    continue
                if r.id in owner_rows:
                    placed.append((r, False, maybe(r)))
                elif incomplete(r):
                    # A row with a party on it but no sender, or no recorded receiver (an import
                    # that names the other side of a phone's own message or call but not the
                    # phone's line): it may be contact, it may not. One a third party sent is
                    # not (CodeRabbit on #264).
                    if may_be_between(r, a_ids, b_ids):
                        placed.append((r, True, False))
                elif involves_all(r, [a_ids, b_ids]):
                    placed.append((r, False, maybe(r)))
                elif may_name_more(r, [a_ids, b_ids]):
                    placed.append((r, True, False))
            named = [
                r
                for r in rows
                if r.ts_utc is not None
                and (r.id in owner_rows or (r.accounts & a_ids and r.accounts & b_ids))
            ]
            return rows, owner_rows, placed, named

        k = (
            "absence",
            tuple(sources),
            frozenset(a_ids),
            frozenset(b_ids),
            tuple(p.channels),
            tuple(p.call_kinds),
            calls_only,
            None if caller_ids is None else frozenset(caller_ids),
            tuple(p.person_ids),
            bool(p.account_ids or p.handles),
            frozenset(both),
        )
        rows, owner_rows, placed, named = keep(data, k, read)
        found: list[Row] = []
        unplaced: list[Row] = []
        for r, only_unplaced, may in placed:
            if only_unplaced:
                if r.ts_utc is None or in_window(r.ts_utc, p.window):
                    unplaced.append(r)
            elif r.ts_utc is None or (may and in_window(r.ts_utc, p.window)):
                unplaced.append(r)
            elif in_window(r.ts_utc, p.window):
                found.append(r)

        # A party's number written in another spelling or form ("+1" or not, seven digits,
        # another country's prefix, a chat app): its rows may be contact, never "none found".
        forms, forms_line = other_form_rows(
            data,
            (a.keys, b.keys),
            (a_ids, b_ids),
            sources,
            p.channels,
            p.window,
            messages=not calls_only,
            skip=[r.id for r in unplaced + found],  # already found, or already held
        )
        unplaced += forms
        if forms_line:
            notes = [*notes, forms_line]
        # A call that names neither side (an Android voicemail row, a withheld number with no
        # line of the phone's own) may be a call between the two parties: it is never read as
        # absent, so the absence stays open and the rows are named (overseer, 2026-12-15).
        pids = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
        sideless = [
            r
            for r in calls_with_no_side(data, sources, p.device_ids, pids, also=both)
            if channel_ok(r, p.channels) and (r.ts_utc is None or in_window(r.ts_utc, p.window))
        ]

        # A call whose record names several people on one side stores the first: with the others it
        # is a call too, so the absence stays open and the call is named.
        several, several_line = calls_also_naming(
            data,
            (a.keys, b.keys),
            (a_ids, b_ids),
            sources,
            p.channels,
            p.window,
            pids=pids,
            caller=None if caller_ids is None else int(caller_ids is b_ids),
            kinds=p.call_kinds,
            skip=[r.id for r in unplaced + found],
        )

        # "no contact" is not contradicted by a call nobody is shown to have answered
        names_calls = CALL_CHANNEL in {c.strip().lower() for c in p.channels}
        unanswered = [] if names_calls else _unanswered(data, found)
        if len(found) > len(unanswered):  # beside contact, such a call is shown with it
            shown = "; ".join(
                f"{r.id} ({r.kind} on {r.app}) at {local_str(data, r)}" for r in found
            )
            return self.done(
                assumption_id,
                CheckOutcome.FAIL,
                searched,
                sentences(f"Found {len(found)} inside the window: {shown}", notes),
                [r.id for r in found],
                sources,
            )

        if unanswered:
            shown = "; ".join(f"{r.id} on {r.app} at {local_str(data, r)}" for r in unanswered)
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    ("1 call" if len(unanswered) == 1 else f"{len(unanswered)} calls")
                    + " between them inside the window, and no record shows "
                    + ("it was" if len(unanswered) == 1 else "any was")
                    + " answered (logged missed or as voicemail, or with no length above 0): "
                    + shown,
                    [
                        f"{r.id} writes two different lengths, so whether it was answered is open"
                        for r in unanswered
                        if r.id in data.two_lengths["open"]
                    ],
                    "Whether such a call is contact is for an examiner to say",
                    notes,
                ),
                [r.id for r in unanswered],
                sources,
            )

        # A number nobody is tied to may be the other party's too.
        nobodys = [
            r
            for calls in ((True,) if calls_only else (False, True))
            for r in untied_rows(
                data,
                p,
                (a_ids, b_ids),
                sources,
                p.channels,
                p.window,
                calls=calls,
                first=None if caller_ids is None else int(caller_ids is b_ids),
                skip=[*(r.id for r in [*unplaced, *sideless, *several]), *owner_rows],
            )
        ]

        # Rows that name both parties inside the window and are held only because they may not
        # be of the kind the claim names: never said to lack a party or a time (fidelity
        # check, 2026-12-22). One held only as another spelling of a number (`forms`) is named by
        # `forms_line`.
        between = [
            r
            for r in unplaced
            if r.ts_utc is not None
            and in_window(r.ts_utc, p.window)
            and (r.id in owner_rows or involves_all(r, [a_ids, b_ids]))
        ]
        between_ids, form_ids = {r.id for r in between}, {r.id for r in forms}
        unsure = [r for r in between if r.id not in form_ids]
        untied = [r for r in unplaced if r.id not in between_ids]
        both_named = (
            between
            or several
            or any(
                r.id in both and r.ts_utc is not None and in_window(r.ts_utc, p.window)
                for r in unplaced + sideless
            )
            or any(in_window(r.ts_utc, p.window) for r in named)  # type: ignore[arg-type]
        )
        gaps = _coverage_gaps(data, p.window, p.channels, sources)
        gaps += _party_gaps(data, p.channels, sources, [(a.label, a_ids), (b.label, b_ids)])
        lines = (
            [
                "No record inside the window is certain to be contact of the kind the claim rules"
                " out"
                if both_named
                else "No record inside the window names both parties"
            ]
            if unplaced or sideless or several or nobodys
            else ["Found none"]
        )
        empty = [r for r in unsure if r.no_words]
        messages = [r for r in unsure if r.kind == "message" and not r.no_words]
        calls = [r for r in unsure if r.kind == "call"]
        lines += why_service(messages, p.channels, "messages between them in the window")
        if empty:
            lines.append(
                f"{len(empty)} messages between them in the window have {NO_WORDS}, so they are not"
                f" shown to be contact: {', '.join(r.id for r in empty)}"
            )
        so = "may be the calls the claim rules out"
        lines += why_held(calls, p.call_kinds, "between them in the window", so)
        more = [r for r in untied if r.more_receivers and not incomplete(r)]
        untied = [r for r in untied if r not in more]
        if more:
            lines.append(
                f"{len(more)} messages {MAY_LEAVE_OUT}, so they may be contact between the two: "
                + ", ".join(r.id for r in more)
            )
        if untied:
            lines.append(
                f"{len(untied)} rows could not be placed in the window or tied to both "
                f"parties: {', '.join(r.id for r in untied)}"
            )
        if sideless:
            shown = ", ".join(r.id for r in sideless[:SIDELESS_SHOWN])
            more = (
                f" and {len(sideless) - SIDELESS_SHOWN} more"
                if len(sideless) > SIDELESS_SHOWN
                else ""
            )
            lines.append(
                f"{len(sideless)} calls in the searched sources, in the window or with no usable "
                f"time, name neither side (no account is stored on either side of the row, "
                f"though the source row may state a number), so any of them may be a call "
                f"between the parties: {shown}{more}"
            )
        if several:
            lines.append(several_line)
        if nobodys:
            lines.append(untied_line(data, nobodys, (a_ids, b_ids), "records", b))
        if not unplaced and not sideless and not several and not nobodys and not gaps:
            lines.append("Every source is a full extraction whose records span the window")
            return self.done(
                assumption_id, CheckOutcome.PASS, searched, sentences(lines, notes), [], sources
            )
        lines += gaps
        lines.append("Not found does not mean there was no contact")
        return self.done(
            assumption_id,
            CheckOutcome.INCONCLUSIVE,
            searched,
            sentences(lines, notes),
            [
                r.id
                for r in unplaced
                + sideless[:SIDELESS_SHOWN]
                + several[:SIDELESS_SHOWN]
                + untied_cited(data, nobodys, (a_ids, b_ids))
            ],
            sources,
        )


def _unanswered(data: CaseData, rows: list[Row]) -> list[Row]:
    """The calls among the rows that no record shows were answered: logged missed or as a
    voicemail, or stored with no length or a length of 0, unless it writes two above 0."""
    answered = data.two_lengths["answered"]
    missed = {
        cid for (cid,) in data.conn.execute("SELECT id FROM calls WHERE direction = 'missed'")
    }
    return [
        r
        for r in rows
        if r.kind == "call"
        and (
            (not r.duration_s and r.id not in answered)
            or r.id in missed
            or r.call_kind == CallKind.VOICEMAIL
        )
    ]


def _party_gaps(
    data: CaseData,
    channels: tuple[str, ...],
    sources: list[str],
    sides: list[tuple[str, set[str]]],
) -> list[str]:
    """Plain statements of each app the claim names on which a party holds no account in the
    searched sources: no record there could tie that party to contact, so finding none there
    shows nothing ("never communicated with SMITH over Instagram", where no Instagram account
    is known to be SMITH's)."""
    gaps: list[str] = []
    searched = set(sources)
    for app in channels:
        if app.strip().lower() == CALL_CHANNEL:
            continue
        # a service ('imessage') is on whichever apps hold messages stored as it
        holders = (
            _service_apps(data, app.strip().lower(), sources)
            if app.strip().lower() in SERVICE_CHANNELS
            else set()
        ) | {app.strip().lower()}
        for label, ids in sides:
            if not any(
                (acc := data.accounts.get(i)) is not None
                and acc.source_id in searched
                and acc.app.strip().lower() in holders
                for i in ids
            ):
                gaps.append(
                    f"{label} has no {app} account in the searched sources, so contact on"
                    f" {app} can be neither found nor ruled out"
                )
    return gaps


def _coverage_gaps(
    data: CaseData, window: TimeWindow, channels: tuple[str, ...], sources: list[str]
) -> list[str]:
    """Plain statements of why the searched sources cannot show an absence."""
    if not sources:
        return ["No evidence source was searched"]
    gaps: list[str] = []
    start = window.start_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    end = window.end_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    for sid in sources:
        info = data.sources[sid]
        if info.fidelity is not Fidelity.FULL_EXTRACTION:
            kind = info.fidelity.value.replace("_", " ")
            gaps.append(f"{sid} is a {kind}, which cannot show that something is absent")
        lo, hi = data.conn.execute(
            "SELECT min(t), max(t) FROM (SELECT source_id, ts_utc AS t FROM messages m"  # noqa: S608  (constant SQL; values are bound)
            f" WHERE source_id = ? AND {NOT_COPY}"
            " UNION ALL SELECT source_id, ts_utc FROM calls WHERE source_id = ?) JOIN sources s"
            f" ON s.id = source_id WHERE {usable_sql('t', 's.imported_at_utc')}",
            (sid, sid),
        ).fetchone()
        if lo is None or lo > start or hi < end:
            span = f"{lo} to {hi}" if lo else "no dated records"
            gaps.append(f"{sid}'s dated records ({span}) do not span the window")
        read = data.apps_read.get(sid)
        if read is not None and not channels:
            gaps.append(
                f"{sid} holds the records of only some apps ({', '.join(sorted(read)) or 'none'}"
                "), so contact on any other app was not searched there"
            )
        for app in channels:
            service = app.strip().lower() in SERVICE_CHANNELS
            # a service ('imessage') is read in full when every app on the source that may
            # hold it is (`read_apps_for`), as LEAPP lists "native messages", never a service
            if read is not None and read_apps_for(data, sid, [app]) - read:
                gaps.append(
                    f"{sid} did not read every {app} record (only some apps' records were "
                    "imported from it), so contact there is not ruled out"
                )
            if app.strip().lower() == "call":
                (n,) = data.conn.execute(
                    "SELECT count(*) FROM calls WHERE source_id = ?", (sid,)
                ).fetchone()
            elif service:
                # the messages the source stored as that service, beside an app of its name
                # (counted in SQL by source, copies left out: Claude review on #289); a case
                # made before the side tables stores none
                stored = (
                    data.conn.execute(
                        "SELECT count(*) FROM messages m JOIN message_services s"  # noqa: S608  (constant SQL; values are bound)
                        " ON s.message_id = m.id WHERE m.source_id = ? AND s.service = ?"
                        f" AND {NOT_COPY}",
                        (sid, app.strip().lower()),
                    ).fetchone()[0]
                    if data.services
                    else 0
                )
                n = (
                    stored
                    + data.conn.execute(
                        "SELECT count(*) FROM messages m JOIN threads t ON t.id = m.thread_id"  # noqa: S608  (constant SQL; values are bound)
                        f" WHERE m.source_id = ? AND lower(t.app) = lower(?) AND {NOT_COPY}",
                        (sid, app),
                    ).fetchone()[0]
                )
            else:
                (n,) = data.conn.execute(
                    "SELECT (SELECT count(*) FROM messages m JOIN threads t ON t.id = m.thread_id"  # noqa: S608  (constant SQL; values are bound)
                    " WHERE m.source_id = ? AND lower(t.app) = lower(?)"
                    f" AND {NOT_COPY})"
                    " + (SELECT count(*) FROM calls WHERE source_id = ? AND lower(app) = lower(?))",
                    (sid, app, sid, app),
                ).fetchone()
            if n == 0:
                gaps.append(f"{sid} has no {app} records at all, so {app} may not be covered")
    return gaps


def _service_apps(data: CaseData, service: str, sources: list[str]) -> set[str]:
    """The apps (lowercase) of the searched sources' threads that hold a message stored as the
    service."""
    ids = {mid for mid, sv in data.services.items() if sv == service}
    if not ids:
        return set()
    out: set[str] = set()
    for mid, app, sid in data.conn.execute(
        "SELECT m.id, t.app, m.source_id FROM messages m JOIN threads t ON t.id = m.thread_id"
        " JOIN message_services s ON s.message_id = m.id WHERE s.service = ?",
        (service,),
    ):
        if mid in ids and sid in sources:
            out.add(str(app).strip().lower())
    return out


def _calling_side(p: AssumptionParams, a: Party, b: Party) -> Party | None:
    """The one party `called_by` names, in `parties` order (each person, then the accounts
    together): one person, or exactly the accounts; else None (as the count check reads
    `sent_by`)."""
    order = [*p.person_ids, *(["accounts"] if p.account_ids or p.handles else [])]
    if len(p.called_by) == 1 and p.called_by[0] in p.person_ids:
        at = order.index(p.called_by[0])
    elif set(p.called_by) == set(p.account_ids) and not set(p.called_by) & set(p.person_ids):
        at = order.index("accounts")
    else:
        return None
    return (a, b)[at] if at < 2 else None

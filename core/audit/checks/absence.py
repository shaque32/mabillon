"""Coverage-aware absence check: was there contact between two parties in a window?

"Not found" never means "did not happen". Finding contact fails the assumption. Finding none
passes only when every searched source is a full extraction whose dated records span the
whole window; otherwise the result is inconclusive, and both outcomes state exactly what was
searched and what the sources could and could not show.
"""

from __future__ import annotations

from core.audit.checks._common import (
    CALL_CHANNEL,
    NOT_COPY,
    SIDELESS_SHOWN,
    CaseData,
    Row,
    calls_for_accounts,
    calls_with_no_side,
    channel_ok,
    in_window,
    incomplete,
    incomplete_beside,
    involves_all,
    local_str,
    may_be_between,
    messages_for_accounts,
    owners_calls,
    parties,
    sentences,
    window_str,
    zone_notes,
)
from core.audit.checks.base import TemplateCheck
from core.contracts import AssumptionParams, CheckOutcome, CheckResult, Fidelity, TimeWindow


class AbsenceCheck(TemplateCheck):
    name = "absence"
    # 1.1.0: a call on the phone that names only the other side is a call with the phone's
    # owner when the phone's one confirmed device_owner stipulation makes one party its owner,
    # as the time and caller checks read it (`owners_calls`): found, not left unplaced.
    # 1.1.1: a call that names neither side holds it open (overseer, 2026-12-15).
    version = "1.1.1"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        if p.window is None:
            raise ValueError("the absence check needs a window")
        sources = data.sources_for(p.device_ids)
        a, b = parties(data, p)
        a_ids, b_ids = data.account_ids(a.keys), data.account_ids(b.keys)
        on = ", ".join(p.channels) if p.channels else "every channel, calls included"
        # a call-only absence reads calls alone, on every app (Claude review on #287)
        calls_only = [c.strip().lower() for c in p.channels] == [CALL_CHANNEL]
        kinds = "Calls on every app" if calls_only else f"Messages and calls on {on}"
        searched = (
            f"{kinds} between {a.describe()} and {b.describe()} in "
            f"{', '.join(sources) or 'no sources'}; window {window_str(p.window)}."
        )
        notes = a.notes + b.notes + zone_notes(data, p.window, sources)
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

        everyone = a_ids | b_ids
        # a call-only absence reads call rows alone: a message whose app is named "Call" (a
        # UFDR source label) is no call (CodeRabbit on #287)
        rows: list[Row] = calls_for_accounts(data, everyone)
        if not calls_only:
            rows = messages_for_accounts(data, everyone) + rows
        rows = [r for r in rows if r.source_id in sources and channel_ok(r, p.channels)]
        found: list[Row] = []
        unplaced: list[Row] = []
        owner_rows = owners_calls(data, p, rows, [a_ids, b_ids])
        # A message in a chat with a party that names neither side, such as the phone's own
        # message in a LEAPP chat (Greptile on #264): it may be contact too.
        seen = {r.id for r in rows}
        rows += [
            r
            for r in incomplete_beside(data, everyone)
            if r.id not in seen
            and r.source_id in sources
            and channel_ok(r, p.channels)
            and (not calls_only or r.kind == "call")
        ]
        for r in rows:
            if r.id in owner_rows:
                if r.ts_utc is None:
                    unplaced.append(r)
                elif in_window(r.ts_utc, p.window):
                    found.append(r)
            elif incomplete(r):
                # A row with a party on it but no sender, or no recorded receiver (an import
                # that names the other side of a phone's own message or call but not the
                # phone's line): it may be contact, it may not. One a third party sent is not
                # (CodeRabbit on #264).
                if not may_be_between(r, a_ids, b_ids):
                    continue
                if r.ts_utc is None or in_window(r.ts_utc, p.window):
                    unplaced.append(r)
            elif involves_all(r, [a_ids, b_ids]):
                if r.ts_utc is None:
                    unplaced.append(r)
                elif in_window(r.ts_utc, p.window):
                    found.append(r)

        # A call that names neither side (an Android voicemail row, a withheld number with no
        # line of the phone's own) may be a call between the two parties: it is never read as
        # absent, so the absence stays open and the rows are named (overseer, 2026-12-15).
        pids = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
        sideless = [
            r
            for r in calls_with_no_side(data, sources, p.device_ids, pids)
            if channel_ok(r, p.channels) and (r.ts_utc is None or in_window(r.ts_utc, p.window))
        ]

        if found:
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

        gaps = _coverage_gaps(data, p.window, p.channels, sources)
        gaps += _party_gaps(data, p.channels, sources, [(a.label, a_ids), (b.label, b_ids)])
        lines = (
            ["No record inside the window names both parties"]
            if unplaced or sideless
            else ["Found none"]
        )
        if unplaced:
            lines.append(
                f"{len(unplaced)} rows could not be placed in the window or tied to both "
                f"parties: {', '.join(r.id for r in unplaced)}"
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
        if not unplaced and not sideless and not gaps:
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
            [r.id for r in unplaced + sideless[:SIDELESS_SHOWN]],
            sources,
        )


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
        for label, ids in sides:
            if not any(
                (acc := data.accounts.get(i)) is not None
                and acc.source_id in searched
                and acc.app.strip().lower() == app.strip().lower()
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
            "SELECT min(t), max(t) FROM (SELECT ts_utc AS t FROM messages m WHERE source_id = ?"  # noqa: S608  (constant SQL; values are bound)
            f" AND {NOT_COPY}"
            " UNION ALL SELECT ts_utc FROM calls WHERE source_id = ?) WHERE t IS NOT NULL",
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
            if read is not None and app.strip().lower() not in read:
                gaps.append(
                    f"{sid} did not read every {app} record (only some apps' records were "
                    "imported from it), so contact there is not ruled out"
                )
            if app.strip().lower() == "call":
                (n,) = data.conn.execute(
                    "SELECT count(*) FROM calls WHERE source_id = ?", (sid,)
                ).fetchone()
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

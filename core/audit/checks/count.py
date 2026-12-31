"""Count check: how many messages, or calls, one phone holds between two parties in a window."""

from __future__ import annotations

from core.audit.checks._common import (
    CALL_CHANNEL,
    NO_WORDS,
    SIDELESS_SHOWN,
    CaseData,
    Party,
    Row,
    apps_not_read,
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
    may_be_between,
    may_name_more,
    messages_for_accounts,
    names_line_twice,
    naming_both,
    only_on_others,
    other_form_rows,
    owners_calls,
    parties,
    phone_side,
    placed_by,
    read_apps_for,
    sentences,
    why_held,
    why_service,
    why_unplaced,
    window_str,
    writes_two_lengths,
    zone_notes,
)
from core.audit.checks._elsewhere import names_no_app, untied_line, untied_rows
from core.audit.checks.base import TemplateCheck
from core.contracts import AssumptionParams, CheckOutcome, CheckResult, Fidelity
from core.enrich.records import TEXTS_APART
from core.enrich.text import digits

_OPS = {"eq": "exactly", "ge": "at least", "le": "at most"}


# seconds within which a row with the same words as the row before it may be the same message;
# the rows chain, so three copies a second and a half apart are one group (`look_alike_groups`)
TWIN_S = 2


def look_alikes_matter(n: int, twins: int, want: int, op: str) -> bool:
    """True when the claim's answer differs somewhere between n - twins and n counted
    messages, so look-alike rows must hold the count open: "exactly 12" over 17 rows with 5
    look-alikes, but not "at least 5" over 10 rows with 2, nor "at most 20" over 17."""
    lo = n - twins
    if not twins:
        return False
    if op == "ge":
        return lo < want <= n
    if op == "le":
        return lo <= want < n
    return lo <= want <= n  # eq: below lo or above n the answer is the same at every number


def look_alike_groups(rows: list[Row]) -> list[list[Row]]:
    """The rows that repeat one another's words (folded case and spaces), each within TWIN_S
    seconds of the one before, in groups of two or more in time order: rows a count may hold
    as one message. Rows with no words (a picture-only MMS, an attachment) repeat one another
    too: one such message stored twice would otherwise count as two, and "at least 2" pass on
    it (count 1.4.1, import check 2026-12-19). A record that holds two different texts
    (`two_texts`) repeats a row with either. The rows chain on purpose: a group only holds a
    count open, never passes or fails it, so a longer group errs toward the expert (CodeRabbit
    on #265).
    The app, sender and direction are left out on purpose: one message's copies in two stores
    can carry different labels ("Native Messages" in one, a number written "9198887386" or no
    sender at all in the other, as on the Android 13 development phone), so a group may be one
    message of any sender in it."""
    timed = sorted((r for r in rows if r.ts_utc is not None), key=lambda r: r.ts_utc)
    group_of = list(range(len(timed)))
    last: dict[str, int] = {}  # rows are in time order, so the latest copy is the nearest
    for i, r in enumerate(timed):
        texts = {" ".join(t.casefold().split()) for t in (r.text or "").split(TEXTS_APART)}
        near = [last[t] for t in sorted(texts) if t in last]
        beside = sorted({group_of[j] for j in near
                         if (r.ts_utc - timed[j].ts_utc).total_seconds() <= TWIN_S})  # fmt: skip
        if beside:
            group_of[i] = beside[0]
            if beside[1:]:  # each of its two texts repeats a row of another group: all are one
                group_of = [beside[0] if g in beside else g for g in group_of]
        last |= dict.fromkeys(texts, i)
    groups: dict[int, list[Row]] = {}
    for g, r in zip(group_of, timed, strict=True):
        groups.setdefault(g, []).append(r)
    return [g for g in groups.values() if len(g) > 1]


def look_alike(rows: list[Row]) -> int:
    """How many of the rows repeat an earlier row's words within TWIN_S seconds
    (`look_alike_groups`): rows a count may hold twice. A look-alike only holds a count open,
    never passes or fails it: the count passes or fails only when every number from n -
    look-alikes to n gives that answer (CodeRabbit and the Claude review on #265)."""
    return sum(len(g) - 1 for g in look_alike_groups(rows))


def fewest_messages(
    chosen: list[Row],
    rows: list[Row],
    groups: list[list[Row]] | None = None,
    senders: set[str] | None = None,
    any_chosen: bool = False,
    beyond: set[str] | None = None,
) -> int:
    """The fewest messages the `chosen` rows (those of `rows` a count keeps, such as one
    side's) may hold: one for each row in no look-alike group of `rows`, and one for each
    group whose every row is chosen. A group that holds a row not chosen may be that row's
    one message, so it may add none: "A to B 'ok'" and "B to A 'ok'" a second apart may be
    B's message alone (CodeRabbit on #265). The groups are read over every row first, before
    a side is chosen; `groups` passes them in when already read. With `senders` (the chosen
    side's accounts), a group holding a chosen row whose every row names that side as sender
    is that side's message too: a copy with no receiver never takes the direction away
    (CodeRabbit on #265). With `any_chosen` (a count of both sides' messages), a group holding
    any chosen row is one message between them, whatever its other rows: a row that names no
    sender or no receiver can only join chosen rows into one message (CodeRabbit on #265).
    `beyond` are rows outside the window counted: a group holding one may be that row's
    message, at its time, so neither of those two readings adds a message (CodeRabbit on
    #265)."""
    if groups is None:
        groups = look_alike_groups(rows)
    ids = {r.id for r in chosen}
    out = beyond or set()
    grouped = {r.id for g in groups for r in g}
    return sum(1 for r in chosen if r.id not in grouped) + sum(
        1
        for g in groups
        if all(r.id in ids for r in g)
        or (
            not any(r.id in out for r in g)
            and (
                (any_chosen and any(r.id in ids for r in g))
                or (
                    senders is not None
                    and any(r.id in ids for r in g)
                    and all(r.sender in senders for r in g)
                )
            )
        )
    )


def each_way_rests_on_look_alikes(
    rows: list[Row],
    a_ids: set[str],
    b_ids: set[str],
    beside: list[Row] | None = None,
    groups: list[list[Row]] | None = None,
) -> bool:
    """True when a message each way may rest on look-alike rows: a side whose rows may hold
    no message (`fewest_messages`), as each of its rows is in a group with the other side's
    row, which may be the one message (CodeRabbit on #265: "A to B 'ok'" and "B to A 'ok'" a
    second apart). Two copies of one side's message still hold a message from that side.
    `beside` are rows never counted (timed rows that name no sender or no receiver) read
    for look-alikes too: "B to no one 'ok'" a second after "A to B 'ok'" may be B's message
    (CodeRabbit on #265). `groups` passes the groups of `rows` + `beside` when already read."""
    return bool(each_way_open_sides(rows, a_ids, b_ids, beside, groups))


def each_way_open_sides(
    rows: list[Row],
    a_ids: set[str],
    b_ids: set[str],
    beside: list[Row] | None = None,
    groups: list[list[Row]] | None = None,
    beyond: set[str] | None = None,
) -> list[set[str]]:
    """The sides (`a_ids`, `b_ids`) whose rows may hold no message of their own
    (`each_way_rests_on_look_alikes`). `beyond` are the rows of `beside` outside the window
    (`fewest_messages`)."""
    pool = rows + (beside or [])
    if groups is None:
        groups = look_alike_groups(pool)
    return [
        ids
        for ids in (a_ids, b_ids)
        if fewest_messages([r for r in rows if r.sender in ids], pool, groups, ids, beyond=beyond)
        == 0
    ]


ONE_SIDE_SILENT = "Not finding a message each way does not mean one was never sent"
_EACH_WAY_OPEN = (
    "A message each way rests on rows that repeat another's words and time, which may be one "
    "message; an expert must decide which rows are the same message"
)


class CountCheck(TemplateCheck):
    """Parties are matched by account identifier, so a renamed handle is still one party.

    A report can leave records out, and phones lose them, so finding fewer than claimed is
    never a fail. Finding more than "exactly" or "at most" allows is a fail: those records are
    there. "At most" can only pass on a full extraction. When any matching message is one the
    extraction tool numbered as a copy of another row, the count neither passes nor fails.

    With 'call' among the channels it counts calls instead, on the other apps named if any
    (validation fill f). A call count never fails: a call log keeps calls that did not connect,
    and an extraction can hold one call twice (two databases, a few seconds apart). It passes
    only when the rows match the claim and no two counted calls with the same party fall
    within DUPLICATE_S of each other; otherwise it is inconclusive.

    With `sent_by` it counts only the messages that side sent (validation R2). A message to the
    other side with no recorded sender may be one of them, so "exactly" and "at most" then
    stay inconclusive unless the known ones already exceed the claim. With `each_way`
    ("exchanged messages", R3) it passes only when each side sent at least one counted message;
    one side's silence is never a fail, since coverage is unknown.
    """

    name = "count"
    # 1.2.1: a message or call that names no sender or no receiver, with a party on it or in a
    # chat with one, keeps "at most" and "exactly" from passing (Greptile on #264).
    # 1.3.0: look-alike rows hold a count open when merging them could change the answer.
    # 1.3.1: both guards together (#264 and #265 merged), and look-alikes read over both
    # sides before a side is chosen and beside timed rows just outside the window, which are
    # never counted (CodeRabbit on #265).
    # 1.4.0: a call on the phone that names only the other side is counted as a call with the
    # phone's owner (`owners_calls`), not left unplaced.
    # 1.4.1 (main): rows with no words are held as look-alikes too.
    # 1.5.0 (contracts 0.10.0): a count on a phone message service ('imessage', 'sms') counts
    # the messages stored as that service, and a message that may be of it (no stored service,
    # or an SMS for an MMS) holds "exactly" and "at most" open; a count of calls keeps only the
    # side that placed them (`called_by`) and the kinds named (`call_kinds`), and a call whose
    # side or kind the source did not give holds them open.
    # 1.5.1: a call that names neither side holds an "exactly" or "at most" count of calls open
    # (overseer, 2026-12-15; #308).
    # 1.6.0: rows on an account that may write a party's number in another spelling or form
    # hold "at most" and "exactly" open (`other_form_rows`); no two spellings are read as one
    # party's. A row that may name one line twice, in two spellings, reads with no side and
    # holds them open (`_sides`, import check 2026-12-16 F1; Claude duet on 8262f6d; overseer
    # on 60b09be).
    # 1.6.1: wording only: only rows that store no account on a side are said to name none,
    # the other held rows are named with their own reason, and so are rows with no time
    # (fidelity check, 2026-12-22).
    # 1.6.2: a source's "Mms" may be RCS too, and only a LEAPP source tells the phone's
    # services apart (`_common.py`).
    # 1.6.3: a call whose stored direction does not bear out its stored sides does not say who
    # placed it (`_side_borne_out`).
    # 1.6.4: a Skype id is one id with and without Skype's own "8:" before it (`norm_identifier`).
    # 1.6.5: "on or about March 13" passes on that day or stays open, never fails (`about_a_day`).
    # 1.6.6: a record that holds two different texts is a look-alike of a row with either. A call
    # written with two lengths above 0 is read as connected, as one with a plain length is. A
    # record stored with no side for what it writes twice holds "exactly" and "at most" open where
    # it names both (`naming_both`).
    # 1.6.7: a date outside 1990 to the import day plus two days is no usable time
    # (core/usable_time.py).
    # 1.6.8: a message stored with no words and no attachment is never counted; it holds "exactly"
    # and "at most" open and is named. So does a sent MMS that names another receiver, where its
    # source may leave out others (`may_name_more`). Calls the import lists as possible copies hold
    # a count of calls open, as messages do.
    # 1.6.9: a vague time ("at midnight on March 12") holds the result open where another reading
    # of it gives the other one (`base._loose_time`).
    # 1.6.10: an account the export shows by name only is that one account, never every account
    # shown so (`account_key`), and one with two confirmed users never settles which of them it
    # was (`_shared_accounts`).
    # 1.6.11: a time the claim calls approximate holds a fail open where half an hour either way
    # changes the result (`base._about_a_time`).
    # 1.6.12: where a name the claim writes may be on another account too, by a saved contact or in
    # other letters, the answer stands only if that account gives the same (`Party.also`).
    # 1.6.14: a message or call between a party and an account no confirmed link ties to anyone may
    # be the other party's, so it holds "exactly" open, and "at most" where it would be one too
    # many (`untied_rows`; Claude duet on #411). A party given as a number or an id is that account
    # alone.
    version = "1.6.14"

    def evaluate(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        if p.window is None or p.expected_count is None or p.count_op is None:
            raise ValueError("the count check needs a window, expected_count and count_op")
        sources = data.sources_for(p.device_ids)
        a, b = parties(data, p)
        a_ids, b_ids = data.account_ids(a.keys), data.account_ids(b.keys)
        calls = CALL_CHANNEL in {c.strip().lower() for c in p.channels}
        if calls:
            return self._calls(assumption_id, p, data)
        on = ", ".join(p.channels) if p.channels else "every channel"
        searched = (
            f"Messages on {on} between {a.describe()} and {b.describe()} on "
            f"{', '.join(p.device_ids)} ({', '.join(sources) or 'no source'}); window "
            f"{window_str(p.window)}."
        )
        notes = a.notes + b.notes + zone_notes(data, p.window, sources)
        if len(sources) != 1 or not a_ids or not b_ids:
            why = (
                "the device is in no single evidence source"
                if len(sources) != 1
                else "a party has no accounts in the data"
            )
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(f"Cannot count: {why}", notes),
                [],
                sources,
            )
        (source_id,) = sources
        source = data.sources[source_id]
        both = naming_both(data, (a.keys, b.keys), (a_ids, b_ids))

        def read() -> tuple[list[Row], ...]:
            """The rows read, none of them by the window, so while reads are kept (`keep`) they
            are read once for every window and zone: the pool on the channels, the rows between
            the two, those between them with no words and no attachment, the rows beside them, the
            rows of both that name no side but may be
            between them, the rows that may be on the service named (`maybe_service` below),
            and the rows read for look-alikes outside the window (`outside` below)."""
            pool = [
                r
                for r in messages_for_accounts(data, a_ids | b_ids)
                if r.source_id == source_id and channel_ok(r, p.channels)
            ]
            tied = [r for r in pool if involves_all(r, [a_ids, b_ids])]
            rows = [r for r in tied if not r.no_words]
            wordless = [r for r in tied if r.no_words]
            seen = {r.id for r in pool}
            beside = [
                r
                for r in incomplete_beside(data, a_ids | b_ids, also=both)
                if r.id not in seen and r.source_id == source_id and channel_ok(r, p.channels)
            ]
            open_rows = [
                r
                for r in pool + beside
                if (incomplete(r) and may_be_between(r, a_ids, b_ids))
                or may_name_more(r, [a_ids, b_ids])
            ]
            maybe_service = list(
                {
                    r.id: r
                    for r in messages_for_accounts(data, a_ids | b_ids)
                    + incomplete_beside(data, a_ids | b_ids, also=both)
                    if r.source_id == source_id
                    and channel_maybe(r, p.channels)
                    and (
                        involves_all(r, [a_ids, b_ids])
                        or (incomplete(r) and may_be_between(r, a_ids, b_ids))
                        or may_name_more(r, [a_ids, b_ids])
                    )
                }.values()
            )
            look = list({r.id: r for r in rows + open_rows}.values())
            return pool, rows, wordless, beside, open_rows, maybe_service, look

        k = (
            "count",
            frozenset(a_ids),
            frozenset(b_ids),
            source_id,
            tuple(p.channels),
            frozenset(both),
        )
        pool, rows, wordless, beside, open_rows, maybe_service, look = keep(data, k, read)
        # Rows that may be messages between the two sides but name no sender or no receiver
        # (a LEAPP chat names a sender only, and a phone's own message often neither side).
        unplaced = [r for r in open_rows if r.ts_utc is None or in_window(r.ts_utc, p.window)]
        empty = [r for r in wordless if r.ts_utc is None or in_window(r.ts_utc, p.window)]
        # A party's number written in another spelling or form: its rows may be among
        # them, so "at most" and "exactly" do not pass over them.
        forms, forms_line = other_form_rows(
            data,
            (a.keys, b.keys),
            (a_ids, b_ids),
            [source_id],
            p.channels,
            p.window,
            calls=False,
            skip=[r.id for r in rows],  # a row already read as between the two is counted
        )
        unplaced += [r for r in forms if r.id not in {x.id for x in unplaced}]
        form_ids = {r.id for r in forms}
        if forms_line:
            notes = [*notes, forms_line]
        counted = [r for r in rows if r.ts_utc is not None and in_window(r.ts_utc, p.window)]
        # Messages that may be on the service the channels name but are not stored as it (no
        # stored service on a phone's own messages app, or an SMS for an MMS): never counted,
        # and they hold "exactly" and "at most" open like rows that name no side.
        other_service = [
            r for r in maybe_service if r.ts_utc is None or in_window(r.ts_utc, p.window)
        ]
        # Look-alikes are read over both sides, before a side is chosen, and beside the timed
        # rows that name no sender or no receiver: a row of the side counted may be a copy of
        # one of those, and one may join two counted rows into one message, "ok" at 0, 2 and 4
        # seconds (CodeRabbit on #265). Those rows are never counted.
        timed_unplaced = [r for r in unplaced if r.ts_utc is not None]
        # Timed rows outside the window are read for look-alikes too, never counted: "B to A
        # 'ok'" a second before the window opens may be the one message that "A to B 'ok'" at
        # its start copies (CodeRabbit on #265). Only rows that chain to a counted row join its
        # group, so the rest change nothing.
        placed = {r.id for r in counted + timed_unplaced}
        outside = [
            r
            for r in look
            if r.ts_utc is not None and r.id not in placed and not in_window(r.ts_utc, p.window)
        ]
        # Timed rows that may be on the service named are read for look-alikes too, never
        # counted: "ok" stored as iMessage at 0 and 3 seconds with an "ok" of no stored service
        # at 1 second may be one message (CodeRabbit on #289). Outside the window they are
        # `beyond`, as above.
        taken = placed | {r.id for r in outside}
        maybe_timed = [r for r in maybe_service if r.ts_utc is not None and r.id not in taken]
        inside = {
            r.id for r in maybe_timed if r.ts_utc is not None and in_window(r.ts_utc, p.window)
        }
        outside += [r for r in maybe_timed if r.id not in inside]
        timed_unplaced = timed_unplaced + [r for r in maybe_timed if r.id in inside]
        beyond = {r.id for r in outside}
        between = counted + timed_unplaced + outside
        groups = look_alike_groups(between)
        no_time = [r for r in rows if r.ts_utc is None]
        if (p.sent_by or p.each_way) and a_ids & b_ids:
            # A message from an account both sides hold is no side's alone (Codex on #172).
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(
                    "Cannot count by direction: the two sides share an account, so which side "
                    "sent a message is not known",
                    notes,
                ),
                [],
                sources,
            )
        lines: list[str] = []
        unknown_sender: list[Row] = []
        one_side_silent = False
        each_way_open = False
        each_way_peers: list[Row] = []
        side_ids: set[str] | None = None
        if p.sent_by:
            side = _sending_side(p, a, b)
            if side is None:
                return self.done(
                    assumption_id,
                    CheckOutcome.INCONCLUSIVE,
                    searched,
                    sentences("Cannot count: sent_by is not exactly one side", notes),
                    [],
                    sources,
                )
            mine, theirs = (a_ids, b_ids) if side is a else (b_ids, a_ids)
            side_ids = mine
            # the phone sent an MMS that names no sender, so it is never the other party's
            devices = [
                d for (d,) in data.conn.execute(
                    "SELECT id FROM devices WHERE source_id = ?", (source_id,)
                )
            ]  # fmt: skip
            pids = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
            owner_at = phone_side(data, devices[0] if len(devices) == 1 else None, pids)
            other_side = owner_at is not None and (a, b)[owner_at] is not side

            def phones_own(r: Row) -> bool:
                """An MMS written on the phone, where the phone is the side not counted."""
                here = r.direction == "outgoing" or r.id in data.written_not_sent
                return other_side and r.more_receivers and here

            unknown_sender = [
                r
                for r in pool
                if r.sender is None
                and set(r.recipients) & theirs
                and (r.ts_utc is None or in_window(r.ts_utc, p.window))
            ]
            counted = [r for r in counted if r.sender in mine]
            # Only a row the sending side may have sent can be one of its messages.
            unplaced = [
                r
                for r in unplaced
                if (
                    r.sender is None
                    and (not r.recipients or r.more_receivers or set(r.recipients) & theirs)
                    and not phones_own(r)
                )
                or r.sender in mine
                # a number in another spelling may be either side's (`other_form_rows`)
                or r.id in form_ids
            ]
            no_time = [r for r in no_time if r.sender in mine]
            empty = [r for r in empty if r.sender in mine]
            other_service = [
                r
                for r in other_service
                if (r.sender is None and not phones_own(r)) or r.sender in mine
            ]
            searched += f" Only messages {side.describe()} sent."
            if unknown_sender:
                lines.append(
                    f"{len(unknown_sender)} messages to {(b if side is a else a).describe()} "
                    "have no recorded sender, so they may be among them: "
                    + ", ".join(r.id for r in unknown_sender)
                )
        if p.each_way:
            by_a = sum(1 for r in counted if r.sender in a_ids)
            by_b = sum(1 for r in counted if r.sender in b_ids)
            lines.append(f"{a.describe()} sent {by_a} of them and {b.describe()} sent {by_b}")
            one_side_silent = not (by_a and by_b)
            if one_side_silent:
                lines.append(ONE_SIDE_SILENT)
            ew_groups = groups  # read over the counted rows and those beside them
            open_sides = (
                []
                if one_side_silent
                else each_way_open_sides(
                    counted, a_ids, b_ids, timed_unplaced + outside, ew_groups, beyond
                )
            )
            if open_sides:
                each_way_open = True
                # the rows never counted that the open side's rows may be copies of, cited;
                # not those beside a side that still holds a message of its own (CodeRabbit on
                # #265)
                ids_counted = {r.id for r in counted}
                open_ids = {r.id for r in counted if any(r.sender in ids for ids in open_sides)}
                each_way_peers = [
                    r
                    for g in ew_groups
                    if any(x.id in open_ids for x in g)
                    for r in g
                    if r.id not in ids_counted
                ]
                lines.append(_EACH_WAY_OPEN)
        n, want, op = len(counted), p.expected_count, p.count_op
        lines.insert(0, f"Counted {n}; the claim says {_OPS[op]} {want}")
        deleted = sum(1 for r in counted if r.deleted)
        if deleted:
            lines.append(f"{deleted} of them carry the source's deletion flag")
        if no_time:
            lines.append(
                f"{len(no_time)} matching messages have no usable time: "
                + ", ".join(r.id for r in no_time)
            )
        if empty:  # named here, never among the ids a count gives as counted
            lines.append(
                f"{len(empty)} messages between them have {NO_WORDS}, so they are not counted: "
                + ", ".join(r.id for r in empty)
            )
        named_already = {r.id for r in unknown_sender}
        # `forms_line` names the rows on another spelling of a number; only a row that stores no
        # sender or no receiver is said to name none (fidelity check, 2026-12-22)
        lines += why_unplaced(
            data,
            [
                r
                for r in unplaced
                if r.id not in named_already
                and (
                    r.id not in form_ids
                    or (
                        incomplete(r)
                        and not names_line_twice(r)
                        and not only_on_others(data, r, a_ids | b_ids)
                    )
                )
            ],
            set(),
            [],
            "messages",
            "they may be among them",
            "name no sender or no receiver",
        )
        if other_service:
            tied = all(involves_all(r, [a_ids, b_ids]) for r in other_service)
            lines += why_service(
                other_service,
                p.channels,
                "messages between them" if tied else "messages that may be between them",
            )
        full = source.fidelity is Fidelity.FULL_EXTRACTION
        if not full:
            lines.append(f"{source_id} is a curated report, so it may omit messages")
        # "At most" and "exactly" need every record on the apps counted (CodeRabbit on #264).
        # a service ('imessage') needs the apps that hold it read in full (`read_apps_for`)
        unread = apps_not_read(data, source_id, read_apps_for(data, source_id, p.channels))
        if unread and op != "ge":
            lines.append(unread)

        copies = sum(1 for r in counted + no_time if r.id in data.numbered_copies)
        if copies:
            lines.append(
                f"{copies} of the matching messages {'is' if copies == 1 else 'are'} listed "
                "by the import as a possible copy of another row (numbered as a copy by the "
                "extraction tool, or with the same direction, time and text as another) or as "
                "possibly several messages joined, so the count may hold one message twice or "
                "several as one; an expert must decide which rows are which messages"
            )
        # A row of the side counted may be a copy of the other side's message (CodeRabbit on
        # #265), so the fewest is read over both sides' rows; with no side chosen it is the
        # rows less their look-alikes (`look_alike`).
        twins = n - fewest_messages(counted, between, groups, side_ids, not p.sent_by, beyond)
        # the other side's rows that make one side's rows look-alikes, cited when they hold the
        # count open (CodeRabbit on #265)
        mine_ids = {r.id for r in counted}
        peers = [
            r for g in groups if any(x.id in mine_ids for x in g) for r in g if r.id not in mine_ids
        ]
        # 1.3.0 (v5 failure hunt, 2026-11-16): a UFDR can hold one message twice with no copy
        # number, a live row and a recovered one or the SMS store and Google Messages (Android
        # 13: 12 TikTok messages stored as 17 rows), so "exactly 12" would fail. The messages
        # number between n - twins and n; the count is held open only when that range spans
        # the claim (Claude review on #265: "at least 5" over 10 rows, 2 of them look-alikes,
        # still holds).
        lo = n - twins
        twins_open = look_alikes_matter(n, twins, want, op)
        if twins:
            # say why when rows with no words were read as repeats (count 1.4.1): an expert
            # sees a picture or attachment alone stored twice, or two sent a second apart
            wordless = any(
                not (g[0].text or "").strip() for g in groups if any(x.id in mine_ids for x in g)
            )
            lines.append(
                f"{twins} of the counted messages repeat another one's words and time "
                f"(within {TWIN_S} seconds)"
                + (
                    ", or have no words beside another row with none (a picture or attachment "
                    "alone, which may be one message stored twice)"
                    if wordless
                    else ""
                )
                + ", so the count may hold one message twice"
                + (
                    " or the other side's message"
                    if p.sent_by and twins > look_alike(counted)
                    else ""
                )
                + (
                    "; an expert must decide which rows are the same message"
                    if twins_open
                    else f", and {lo} to {n} messages all give the same count answer"
                )
            )

        # A number nobody is tied to may be the other party's too.
        untied = (
            untied_rows(
                data,
                p,
                (a_ids, b_ids),
                [source_id],
                p.channels,
                p.window,
                calls=False,
                first=None if side_ids is None else int(side_ids is b_ids),
                skip=[r.id for r in [*rows, *unplaced, *unknown_sender, *other_service, *empty]],
            )
            if op != "ge"
            else []
        )
        if op == "le" and n + len(untied) <= want:
            untied = []  # as many as that still fit the claim
        if copies or twins_open:
            outcome = CheckOutcome.INCONCLUSIVE
        elif op in ("eq", "le") and lo > want:
            outcome = CheckOutcome.FAIL
        elif (
            no_time
            or one_side_silent
            or each_way_open
            or untied
            or ((unknown_sender or unplaced or unread or other_service or empty) and op != "ge")
        ):
            outcome = CheckOutcome.INCONCLUSIVE
        elif op == "eq":
            outcome = CheckOutcome.PASS if n == want else CheckOutcome.INCONCLUSIVE
        elif op == "ge":
            outcome = CheckOutcome.PASS if n >= want else CheckOutcome.INCONCLUSIVE
        else:
            outcome = CheckOutcome.PASS if full else CheckOutcome.INCONCLUSIVE
        if each_way_open and outcome is not CheckOutcome.INCONCLUSIVE:
            # a fail on too many counted rows needs no expert to read the direction (CodeRabbit
            # on #265)
            lines.remove(_EACH_WAY_OPEN)
        if outcome is not CheckOutcome.INCONCLUSIVE:
            untied = []  # the fail rests on the counted rows alone
        if untied:
            lines.append(untied_line(data, untied, (a_ids, b_ids), "messages", b))
        if outcome is CheckOutcome.INCONCLUSIVE and n < want:
            lines.append("Finding fewer than claimed does not mean the others never existed")
        # The outcome rests on the rows that may be among them too (CodeRabbit on #264).
        # ...but not when too many were counted: that FAIL rests on the counted rows alone.
        held_open = outcome is CheckOutcome.INCONCLUSIVE and (
            unplaced or unknown_sender or other_service
        )
        held_open = held_open and op != "ge"
        ids = [
            r.id
            for r in counted
            + no_time
            + ((unknown_sender + unplaced + other_service) if held_open else [])
            + _cited(untied, op)
        ]
        if twins_open:
            ids += [r.id for r in peers]
        if outcome is CheckOutcome.INCONCLUSIVE:
            # cited only when they hold the count open, never beside a fail on the counted rows
            ids += [r.id for r in each_way_peers]
        return self.done(
            assumption_id,
            outcome,
            searched,
            sentences(lines, notes),
            list(dict.fromkeys(ids)),
            [source_id],
        )

    def _calls(self, assumption_id: str, p: AssumptionParams, data: CaseData) -> CheckResult:
        if p.window is None or p.expected_count is None or p.count_op is None:
            raise ValueError("the count check needs a window, expected_count and count_op")
        if p.sent_by or p.each_way:
            raise ValueError("a count of calls reads no direction (sent_by, each_way)")
        sources = data.sources_for(p.device_ids)
        a, b = parties(data, p)
        a_ids, b_ids = data.account_ids(a.keys), data.account_ids(b.keys)
        apps = {c.strip().lower() for c in p.channels} - {CALL_CHANNEL}
        on = ", ".join(sorted(apps)) if apps else "every app"
        kinds = ", ".join(str(k) for k in p.call_kinds)
        searched = (
            f"{kinds.capitalize() + ' calls' if kinds else 'Calls'} on {on} between "
            f"{a.describe()} and {b.describe()} on {', '.join(p.device_ids)} "
            f"({', '.join(sources) or 'no source'}); window {window_str(p.window)}."
        )
        notes = a.notes + b.notes + zone_notes(data, p.window, sources)
        if len(sources) != 1 or not a_ids or not b_ids:
            why = (
                "the device is in no single evidence source"
                if len(sources) != 1
                else "a party has no accounts in the data"
            )
            return self.done(
                assumption_id,
                CheckOutcome.INCONCLUSIVE,
                searched,
                sentences(f"Cannot count: {why}", notes),
                [],
                sources,
            )
        caller_ids: set[str] | None = None
        if p.called_by:
            side = _sending_side(p, a, b, p.called_by)
            if side is None or a_ids & b_ids:
                why = (
                    "called_by is not exactly one side"
                    if side is None
                    else "the two sides share an account, so which side placed a call is not known"
                )
                return self.done(
                    assumption_id,
                    CheckOutcome.INCONCLUSIVE,
                    searched,
                    sentences(f"Cannot count by side: {why}", notes),
                    [],
                    sources,
                )
            caller_ids = a_ids if side is a else b_ids
            searched += f" Only calls {side.describe()} placed."
        (source_id,) = sources
        # A claim that names no app is counted on the phone's call log. A call on any other app that
        # is or may be between them holds "exactly" and "at most" open (duet on #411).
        no_app = not apps or names_no_app(apps)
        read_on = [CALL_CHANNEL] if no_app else sorted(apps)

        def on_app(r: Row) -> bool:
            return not apps or r.app.strip().lower() in apps

        pool = [
            r
            for r in calls_for_accounts(data, a_ids | b_ids)
            if r.source_id == source_id and (no_app or on_app(r))
        ]
        # A call on the phone that names only the other side is a call with the phone's owner
        # when the phone's one confirmed device_owner stipulation makes one party its owner
        # (`owners_calls`, as the time and absence checks read it).
        owner_rows = owners_calls(data, p, pool, [a_ids, b_ids])
        rows = [r for r in pool if involves_all(r, [a_ids, b_ids]) or r.id in owner_rows]

        def side_of(r: Row) -> bool | None:
            return True if caller_ids is None else placed_by(r, caller_ids, owner_rows)

        # A call of another kind than those named, or placed by the other side, is not one of
        # them. One whose kind the source did not give, or whose calling side the row does not
        # record, may be (`kind_maybe`, `placed_by`): never counted, and it holds "exactly" and
        # "at most" open.
        def excluded(r: Row) -> bool:
            return (not kind_ok(r, p.call_kinds) and not kind_maybe(r, p.call_kinds)) or side_of(
                r
            ) is False

        def uncertain(r: Row) -> bool:
            return kind_maybe(r, p.call_kinds) or side_of(r) is None

        rows = [r for r in rows if not excluded(r)]
        # A call with a party on it that names no other side (LEAPP names the other side of a
        # phone's call but not the phone's own line) may be a call between them.
        unplaced = [
            r
            for r in pool
            if r.id not in owner_rows
            and incomplete(r)
            and may_be_between(r, a_ids, b_ids)
            and not excluded(r)
            and (r.ts_utc is None or in_window(r.ts_utc, p.window))
        ]
        forms, forms_line = other_form_rows(
            data,
            (a.keys, b.keys),
            (a_ids, b_ids),
            [source_id],
            read_on,  # the apps named, or every app's calls
            p.window,
            messages=False,
            # a row already read as between the two is counted, or is a call the claim does not
            # mean: one read as the phone owner's is never held here
            skip=[*(r.id for r in rows), *owner_rows],
        )
        unplaced += [r for r in forms if r.id not in {x.id for x in unplaced}]
        if forms_line:
            notes = [*notes, forms_line]
        # A call that names neither side (an Android voicemail row) may be one of theirs: it
        # holds "exactly" and "at most" open, never "at least" (overseer, 2026-12-15).
        # Unlike the caller check, only the claim's own apps are read here, not the "unknown"
        # call log: a count on a chat app is never on a source whose call log holds another
        # package's rows, since that takes every chat app off the read-in-full list
        # (`apps_not_read`; Claude duet on acf65b2).
        pids = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
        both = naming_both(data, (a.keys, b.keys), (a_ids, b_ids), p.call_kinds)
        sideless = [
            r
            for r in calls_with_no_side(data, [source_id], p.device_ids, pids, also=both)
            if (no_app or on_app(r))
            and (not p.call_kinds or data.call_kinds.get(r.id) in {None, *map(str, p.call_kinds)})
            and (r.ts_utc is None or in_window(r.ts_utc, p.window))
        ]
        unplaced += sideless[:SIDELESS_SHOWN]
        # one whose record names several people on a side stores the first (`calls_also_naming`)
        several, several_line = calls_also_naming(
            data,
            (a.keys, b.keys),
            (a_ids, b_ids),
            [source_id],
            read_on,
            p.window,
            pids=pids,
            caller=None if caller_ids is None else int(caller_ids is b_ids),
            kinds=p.call_kinds,
            skip=[
                *(r.id for r in unplaced),
                *(r.id for r in pool if r.id in owner_rows or involves_all(r, [a_ids, b_ids])),
            ],
        )
        beside = [
            r for r in rows if not on_app(r) and (r.ts_utc is None or in_window(r.ts_utc, p.window))
        ]
        rows = [r for r in rows if on_app(r)]
        open_kind = [
            r for r in rows if uncertain(r) and (r.ts_utc is None or in_window(r.ts_utc, p.window))
        ]
        rows = [r for r in rows if not uncertain(r)]
        counted = [r for r in rows if r.ts_utc is not None and in_window(r.ts_utc, p.window)]
        no_time = [r for r in rows if r.ts_utc is None]
        n, want, op = len(counted), p.expected_count, p.count_op
        lines = [f"Counted {n} calls; the claim says {_OPS[op]} {want}"]
        twins = _possible_twins(counted)
        if twins:
            pairs = "; ".join(f"{x} and {y}" for x, y in twins)
            lines.append(
                f"{len(twins)} pairs of counted calls are within {DUPLICATE_S} seconds of each "
                f"other ({pairs}), so the count may hold one call twice; an expert must decide "
                "which rows are the same call"
            )
        copies = [r.id for r in counted + no_time if r.id in data.numbered_copies]
        if copies:
            lines.append(
                f"{len(copies)} of the matching calls {'is' if len(copies) == 1 else 'are'} listed "
                "by the import as a possible copy of another row, so the count may hold one call "
                f"twice; an expert must decide which rows are the same call: {', '.join(copies)}"
            )
        if no_time:
            lines.append(
                f"{len(no_time)} matching calls have no usable time: "
                + ", ".join(r.id for r in no_time)
            )
        # as for messages above: `forms_line` names the calls on another spelling of a number,
        # and only a call that stores one side is said to name no other
        no_side, form_ids = {r.id for r in sideless}, {r.id for r in forms}
        lines += why_unplaced(
            data,
            [
                r
                for r in unplaced
                if r.id not in no_side
                and (r.id not in form_ids or (incomplete(r) and r.accounts & (a_ids | b_ids)))
            ],
            set(),
            [],
            "calls",
            "they may be among them",
            "with a party on them name no other side",
        )
        if sideless and op != "ge":
            shown = ", ".join(r.id for r in sideless[:SIDELESS_SHOWN])
            more = (
                f" and {len(sideless) - SIDELESS_SHOWN} more"
                if len(sideless) > SIDELESS_SHOWN
                else ""
            )
            lines.append(
                f"{len(sideless)} calls in the window or with no usable time name neither side "
                f"(no account is stored on either side of the row, though the source row may "
                f"state a number), so they may be among them: {shown}{more}"
            )
        lines += why_held(open_kind, p.call_kinds, "between them", "may be among them")
        if several and op != "ge":
            lines.append(several_line)
        # A row with no length, or a zero length, may be a call that never connected, so it
        # cannot count toward "spoke N times". One written with two lengths, both above 0, was
        # answered whichever is right (`CaseData.two_lengths`), unless it is logged missed.
        sql = "SELECT id FROM calls WHERE direction = 'missed'"
        answered = data.two_lengths["answered"] - {i for (i,) in data.conn.execute(sql)}
        silent = [r.id for r in counted if not r.duration_s and r.id not in answered]
        two = sum(1 for i in silent if writes_two_lengths(data, i))
        if two:
            # one of the two is 0, or the call is logged missed
            calls = "counted call writes" if two == 1 else "counted calls write"
            lines.append(f"{two} {calls} two different lengths and may not have connected")
        unconnected = len(silent) - two
        if unconnected:
            lines.append(
                f"{unconnected} counted calls have no length or a zero length, so they may not "
                "have connected"
            )
        deleted = sum(1 for r in counted if r.deleted)
        if deleted:
            lines.append(f"{deleted} of them carry the source's deletion flag")
        full = data.sources[source_id].fidelity is Fidelity.FULL_EXTRACTION
        if not full:
            lines.append(f"{source_id} is a curated report, so it may omit calls")
        unread = apps_not_read(data, source_id, apps)
        if unread and op != "ge":
            lines.append(unread)
        # "exactly" or "at most" N calls on some apps: another app's call with the same number
        # may be one the claim counts, which those apps' rows do not hold (Claude review on
        # #287). "at least" N stays a floor whatever else the phone holds.
        elsewhere = _same_number_elsewhere(data, source_id, apps, a_ids | b_ids, p) if apps else []
        read = {r.id for r in [*beside, *unplaced]}
        elsewhere = [r for r in elsewhere if r.id not in read]
        if beside and op != "ge":
            lines.append(
                f"{len(beside)} calls between them are on another app than the phone's own call "
                f"log, which this count does not read: {', '.join(r.id for r in beside)}"
            )
        if elsewhere and op != "ge":
            lines.append(
                f"{len(elsewhere)} calls on other apps are with an account of the same number, "
                f"which this count does not read: {', '.join(r.id for r in elsewhere)}"
            )
        # A number nobody is tied to may be the other party's too.
        untied = (
            untied_rows(
                data,
                p,
                (a_ids, b_ids),
                [source_id],
                read_on,
                p.window,
                calls=True,
                first=None if caller_ids is None else int(caller_ids is b_ids),
                skip=[
                    *(r.id for r in [*unplaced, *sideless, *beside, *elsewhere, *several]),
                    *owner_rows,
                ],
            )
            if op != "ge"
            else []
        )
        if op == "le" and n + len(untied) <= want:
            untied = []  # as many as that still fit the claim
        if untied:
            lines.append(untied_line(data, untied, (a_ids, b_ids), "calls", b))
        if (
            twins
            or copies
            or no_time
            or silent
            or untied
            or ((unplaced or unread or beside or elsewhere or open_kind or several) and op != "ge")
        ):
            outcome = CheckOutcome.INCONCLUSIVE
        elif op == "eq":
            outcome = CheckOutcome.PASS if n == want else CheckOutcome.INCONCLUSIVE
        elif op == "ge":
            outcome = CheckOutcome.PASS if n >= want else CheckOutcome.INCONCLUSIVE
        else:
            outcome = CheckOutcome.PASS if full and n <= want else CheckOutcome.INCONCLUSIVE
        if outcome is CheckOutcome.INCONCLUSIVE:
            lines.append(
                "A call count never fails: the log keeps calls that did not connect, and one call"
                " can be stored twice"
            )
        held_open = outcome is CheckOutcome.INCONCLUSIVE and op != "ge"
        # The rows that hold an "exactly" or "at most" count open are records it rests on
        # (CodeRabbit on #287).
        ids = [
            r.id
            for r in counted
            + no_time
            + (
                (unplaced + beside + elsewhere + open_kind + several[:SIDELESS_SHOWN])
                if held_open
                else []
            )
            + _cited(untied, op)
        ]
        return self.done(
            assumption_id,
            outcome,
            searched,
            sentences(lines, notes),
            list(dict.fromkeys(ids)),
            [source_id],
        )


def _cited(untied: list[Row], op: str) -> list[Row]:
    """The rows with a number nobody is tied to that a count held open by them cites: for
    "exactly" every one, since an expert who accepts the count must dismiss each other row it names
    (rule 2d). No row accepted or dismissed settles an "at most", so it cites those its line
    lists."""
    return untied if op == "eq" else untied[:SIDELESS_SHOWN]


DUPLICATE_S = 60  # two rows of one call from two databases fall seconds apart


_MIN_DIGITS = 8  # the shortest phone number read, as `phone_digits` reads it


def _whole(d: str) -> str:
    """A number's digits, with the "1" of an 11-digit North American number dropped, so
    "+1 555 000 0001" and "5550000001" are one number and "+44 555 000 0001" is not."""
    return d[1:] if len(d) == 11 and d.startswith("1") else d


def _same_number_elsewhere(
    data: CaseData, source_id: str, apps: set[str], account_ids: set[str], p: AssumptionParams
) -> list[Row]:
    """The calls in the window on the source, on an app outside `apps`, with an account whose
    identifier has the same last ten digits as a party's account (a phone number, written in
    any form). Only other people's accounts are matched, not the phone's own (`device_id`),
    every call of which has the phone's number on it. Matching on ten digits may take two
    numbers as one, which only holds a count open."""
    # the phone's own number as another phone records it (no device_id there) is not another
    # person's: drop a number this source holds as its own, compared whole (a leading "1" of
    # an 11-digit number aside), never by its last ten digits, which another country's number
    # may share (Claude review and CodeRabbit on #287)
    own = {
        _whole(digits(a.identifier))
        for a in data.accounts.values()
        if a.source_id == source_id and a.device_id is not None
    }
    # a number of 8 or 9 digits (a short international number) is matched whole, or as the
    # end of a longer one; ten digits or more by its last ten (CodeRabbit on #287)
    keys = {
        d[-10:]
        for x in account_ids
        if (acc := data.accounts.get(x)) is not None
        and acc.device_id is None
        and len(d := digits(acc.identifier)) >= _MIN_DIGITS
        and _whole(d) not in own
    }
    if not keys or p.window is None:
        return []
    short = [k for k in keys if len(k) < 10]
    twins = {
        a.id
        for a in data.accounts.values()
        if a.source_id == source_id
        and a.app.strip().lower() not in apps
        and a.device_id is None
        and len(d := digits(a.identifier)) >= _MIN_DIGITS
        # a copy of the phone's own number on another app is the owner, not the other party
        and _whole(d) not in own
        and (d[-10:] in keys or any(d.endswith(k) for k in short))
    }
    return [
        r
        for r in calls_for_accounts(data, twins)
        if r.source_id == source_id
        and r.app.strip().lower() not in apps
        and (r.ts_utc is None or in_window(r.ts_utc, p.window))
    ]


def _sending_side(
    p: AssumptionParams, a: Party, b: Party, names: tuple[str, ...] | None = None
) -> Party | None:
    """The one party `sent_by` (or `names`, such as `called_by`) names, in `parties` order
    (each person, then the accounts together): one person, or exactly the accounts; else
    None."""
    names = p.sent_by if names is None else names
    order = [*p.person_ids, *(["accounts"] if p.account_ids or p.handles else [])]
    if len(names) == 1 and names[0] in p.person_ids:
        at = order.index(names[0])
    elif set(names) == set(p.account_ids) and not set(names) & set(p.person_ids):
        at = order.index("accounts")
    else:
        return None
    return (a, b)[at] if at < 2 else None


def _possible_twins(rows: list[Row]) -> list[tuple[str, str]]:
    """Pairs of counted calls (all between the same two parties) DUPLICATE_S seconds apart or
    less."""
    timed = sorted((r.ts_utc, r.id) for r in rows if r.ts_utc is not None)
    out = []
    for i, (tx, x) in enumerate(timed):
        j = i + 1  # by index, so a sparse log is one pass, not a copy per call (Codex on #169)
        while j < len(timed) and (timed[j][0] - tx).total_seconds() <= DUPLICATE_S:
            out.append((x, timed[j][1]))
            j += 1
    return out

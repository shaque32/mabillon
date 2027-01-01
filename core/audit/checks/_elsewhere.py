"""Records the claim may mean that a check's own search passes over: calls on another app when the
claim names none, calls and messages in another phone's log, and messages with a number or account
no confirmed fact ties to anyone. Such a record never settles a claim by itself. It keeps a check
from contradicting one, and the detail names it."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from core.audit.checks._common import (
    CALL_CHANNEL,
    SIDELESS_SHOWN,
    CaseData,
    Key,
    Party,
    Row,
    also_lines,
    bare_key,
    calls_also_naming,
    calls_for_accounts,
    calls_with_no_side,
    channel_maybe,
    channel_ok,
    confirmed_others,
    first_few,
    fmt_key,
    in_window,
    incomplete,
    involves_all,
    keep,
    kind_maybe,
    kind_ok,
    local_str,
    may_be_on,
    messages_by_id,
    messages_for_accounts,
    name_only,
    namespace,
    other_form_rows,
    other_forms,
    phone_side,
    sentence_aligned,
    tied_people,
    two_texts,
)
from core.contracts import AssumptionParams, TimeWindow

# The phone's own call log, as an import names its app when the source names none. The filler
# searches it alone for a number written with no app (ruling R1), so channels of "call" and
# "unknown" mean the claim names no app.
CALL_LOG = "unknown"
_NUMBER_APPS = frozenset({CALL_LOG, "native messages", "facetime"})
_LAYOUT_RE = re.compile(r"[\s().\-]")
_NUMBER_RE = re.compile(r"\+?\d{7,15}", re.ASCII)


def names_no_app(apps: set[str]) -> bool:
    """True when the claim names no app for a call that is searched on the phone's call log."""
    return apps == {CALL_LOG}


def on_apps(apps: set[str]) -> str:
    """The apps a check searches calls on, as its lines name them."""
    if names_no_app(apps):
        return "the phone's own call log"
    return ", ".join(sorted(apps)) if apps else "every app"


def same_number(data: CaseData, keys: Iterable[Key]) -> set[str]:
    """Every account whose identifier is, digit for digit and with its "+" or without, a phone
    number one of these keys writes: the same number on FaceTime or on another phone's list. A run
    of digits with no "+" is a number on an app whose identifiers are numbers alone."""
    numbers = {
        n
        for ns, ident in keys
        if (ns == "tel" or ns in _NUMBER_APPS)
        and _NUMBER_RE.fullmatch(n := _LAYOUT_RE.sub("", ident))
    }
    return {
        a.id
        for a in data.accounts.values()
        if (n := _LAYOUT_RE.sub("", a.identifier)) in numbers
        and (
            n.startswith("+") or namespace(a.app) == "tel" or a.app.strip().lower() in _NUMBER_APPS
        )
    }


@dataclass(frozen=True)
class OtherCall:
    """A call the check's own search passes over that is, or may be, between the two sides."""

    row: Row
    between: bool  # both sides are on it; otherwise it only may be theirs
    placed: int | None  # the side its phone's log says placed it, or None
    direction: str | None
    lacks: str = ""  # what its record leaves out about who was on it, if that is why


def calls_elsewhere(
    data: CaseData,
    p: AssumptionParams,
    keys: tuple[set[Key], set[Key]],
    ids: tuple[set[str], set[str]],
    sources: Iterable[str],
    apps: set[str],
    window: TimeWindow,
    skip: Iterable[str] = (),
) -> list[OtherCall]:
    """The calls in the window, or undated, that are or may be between the two sides and that a
    search of `sources` and `apps` does not read: on another app, when the claim names none, and on
    a phone in the case the claim does not name. With one party, `keys[1]` and `ids[1]` are the
    searched phone's own lines. Rows in `skip` are left out."""
    wanted, phones, done = set(sources), set(p.device_ids), set(skip)
    wide = tuple(own | same_number(data, k) for own, k in zip(ids, keys, strict=True))
    one_party = not (len(p.person_ids) + bool(p.account_ids or p.handles) == 2)
    pids: list[str | None] = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
    any_app = not apps or names_no_app(apps)

    def app_of(r: Row) -> str:
        return r.app.strip().lower()

    def read(r: Row, device: str | None) -> bool:
        """True for a call the check's own search reads."""
        return (
            r.source_id in wanted
            and (not phones or device is None or device in phones)
            and (not apps or app_of(r) in apps)
        )

    def of_interest(r: Row) -> bool:
        return (any_app or app_of(r) in apps) and (r.ts_utc is None or in_window(r.ts_utc, window))

    def side_of(device: str | None) -> int | None:
        """The side the row's phone is: by its owner, or by the lines stored as its own."""
        at = (1 if device in phones else None) if one_party else phone_side(data, device, pids)
        on = [i for i in (0, 1) if at is None and own_lines(data, device) & wide[i]]
        return on[0] if len(on) == 1 else at

    pool = [r for r in calls_for_accounts(data, wide[0] | wide[1]) if of_interest(r)]
    formed, _ = other_form_rows(
        data,
        keys,
        ids,
        data.sources,
        [CALL_CHANNEL],
        window,
        messages=False,
        skip=[r.id for r in pool if involves_all(r, list(wide))],
    )
    several, _ = calls_also_naming(
        data, keys, ids, data.sources, [CALL_CHANNEL], window, pids=pids, skip=done
    )
    no_side = calls_with_no_side(data, data.sources, pids=pids)
    rows = {r.id: r for r in [*pool, *formed, *several, *no_side] if of_interest(r)}
    seen, many, blank = ({r.id for r in x} for x in (formed, several, no_side))
    logged = _logged(data, rows)
    out = []
    for i, r in sorted(rows.items()):
        device, direction = logged[i]
        if i in done or (i not in many and read(r, device)):
            continue
        at = side_of(device)
        both, lacks = involves_all(r, list(wide)), ""
        if i in many and not both:
            lacks = "names several people on one side, of whom only the first is stored"
        elif i in blank and not both:
            # the call log of a phone the claim names has its own line for these
            if (r.source_id in wanted and app_of(r) == CALL_LOG) or not (
                at is not None or r.source_id in wanted
            ):
                continue
            lacks = "names neither side"
        elif incomplete(r) and r.accounts:
            # a log that leaves the phone's own side blank names the other side alone
            other = [y for y in (0, 1) if r.accounts <= wide[y]]
            both = at is not None and 1 - at in other
            if not both and at in other:
                lacks = "names only the phone's own side"
            elif (
                not both
                and at is None
                and any(may_use(data, device, pids, 1 - y, wide[1 - y]) for y in other)
            ):
                lacks = "leaves the phone's own side blank, and that phone may be a party's"
        if not both and not lacks and i not in seen:
            continue
        out.append(OtherCall(r, both and not lacks, _placed(data, r, at, device, direction, wide),
                             direction, lacks))  # fmt: skip
    return out


def own_lines(data: CaseData, device: str | None) -> set[str]:
    """The accounts stored as a phone's own."""
    return {a.id for a in data.accounts.values() if device is not None and a.device_id == device}


def may_use(
    data: CaseData,
    device: str | None,
    pids: Sequence[str | None],
    side: int,
    number: set[str],
) -> bool:
    """Whether a side of the claim may be the user of a phone: a side one of whose accounts
    (`number`) is the phone's own line; else a person, unless confirmed facts give the phone to
    others alone; a number, when confirmed facts give both to one person or, where they do not say,
    unless the phone's own number is stored; never the phone the claim is about."""
    if side >= len(pids):
        return False
    if own_lines(data, device) & number:
        return True
    own = [data.accounts[x] for x in own_lines(data, device)]
    tied = tied_people(data)
    users = {who for _, did, who, status in data.stipulations if did == device
             and status == "confirmed"}.union(*(tied.get(a.key, set()) for a in own))  # fmt: skip
    if (pid := pids[side]) is not None:
        return not users or pid in users
    theirs = set().union(*(tied.get(data.accounts[x].key, set()) for x in number))
    if users and theirs:
        return bool(users & theirs)
    return not any(_NUMBER_RE.fullmatch(_LAYOUT_RE.sub("", a.identifier)) for a in own)


def _placed(
    data: CaseData,
    r: Row,
    at: int | None,
    device: str | None,
    direction: str | None,
    wide: tuple[set[str], ...],
) -> int | None:
    """The side that placed a call, by its phone's log. A phone that received a call did not place
    it, whoever did."""
    if at is None:
        return None
    if direction == "outgoing" and not set(r.recipients) & wide[at]:
        return at
    own = own_lines(data, device) | wide[at]
    if direction in ("incoming", "missed") and (r.sender is None or r.sender not in own):
        return 1 - at
    return None


def _logged(data: CaseData, ids: Iterable[str]) -> dict[str, tuple[str | None, str | None]]:
    """The device and the logged direction of each call."""
    return {
        i: (device, direction)
        for i, device, direction in data.conn.execute(
            "SELECT id, device_id, direction FROM calls"
            " WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(ids)),),
        )
    }


def call_line(data: CaseData, c: OtherCall, labels: Sequence[str]) -> str:
    """One such call: its record, app, phone's log, time, length and who its log says placed it."""
    r = c.row
    app = "the call log" if r.app.strip().lower() == CALL_LOG else r.app
    length = "no recorded length" if r.duration_s is None else f"{r.duration_s} s"
    by = f", {labels[c.placed]} placed it" if c.between and c.placed is not None else ""
    maybe = "" if c.between else ", with a number written another way that may be a party's"
    if c.lacks:
        maybe = f"; its record {c.lacks}"
    return (
        f"{r.id} on {app} in {r.source_id} at {local_str(data, r)}, {length}, logged "
        f"{c.direction or 'unknown'!r}{by}{maybe}"
    )


def far_from(calls: Sequence[OtherCall], sources: Iterable[str]) -> str:
    """Where such calls are, to begin a line."""
    here = set(sources)
    away = any(c.row.source_id not in here for c in calls)
    near = any(c.row.source_id in here for c in calls)
    if away and near:
        return "A call on another app, one that names several people, or one in another phone's log"
    if away:
        return "A call in the log of a phone the claim does not name"
    return "A call on another app, or one that names several people,"


def messages_elsewhere(
    data: CaseData,
    p: AssumptionParams,
    with_words: Iterable[Row],
    party_ids: list[set[str]],
    sources: Iterable[str],
    window: TimeWindow,
    skip: Iterable[str],
) -> list[tuple[Row, str]]:
    """Messages with the claim's words, on its channels, in its window or undated, that may be the
    one described, each with why: one with an account no confirmed fact ties to anyone where a
    person of the claim, or a party it writes by name (`by_a_name`), is missing, and one in the log
    of a phone the claim does not name."""
    tied, wanted, done = tied_people(data), set(sources), set(skip)
    rejected, named = rejected_links(data), by_a_name(data, p)
    phone = {
        a.key
        for a in data.accounts.values()
        if a.device_id is not None and a.device_id in p.device_ids
    }
    out = []
    for r in with_words:
        if (
            r.id in done
            or not (channel_ok(r, p.channels) or channel_maybe(r, p.channels))
            or not (r.ts_utc is None or in_window(r.ts_utc, window))
        ):
            continue
        on = [data.accounts[x] for x in r.accounts if x in data.accounts]
        other = r.source_id not in wanted
        # a claim about one phone means a message with one of that phone's accounts on it
        if other and phone and not any(a.key in phone for a in on) and not incomplete(r):
            continue
        missing = [i for i, ids in enumerate(party_ids) if not r.accounts & ids]
        every = set().union(*party_ids) if party_ids else set()
        # an account an expert said is not a missing person's is not theirs
        ruled = {who for who in missing if who < len(p.person_ids)}
        loose = [
            a
            for a in on
            if a.id not in every
            and not tied.get(a.key)
            and not (ruled and all((a.key, p.person_ids[i]) in rejected for i in ruled))
        ]
        if not named and any(i >= len(p.person_ids) for i in missing):
            continue  # a party written as a number or an id is that account alone
        if len(missing) > len(loose) + incomplete(r):
            continue
        if not other and not (missing and loose):
            continue  # its own search reads it
        why = []
        if missing and loose:
            names = ", ".join(sorted({fmt_key(a.key) for a in loose}))
            why.append(f"no confirmed fact ties {names} to anyone")
        if other:
            why.append(f"it is in {r.source_id}, which the claim does not name")
        if two_texts(r):
            why.append("it holds two different texts")
        if not channel_ok(r, p.channels):
            why.append(f"it may have gone by {may_be_on(r, p.channels)}")
        if not sentence_aligned(p.quoted_text or "", r.text or ""):
            why.append(f"it holds them inside a longer message, {r.text!r}")
        out.append((r, " and ".join(why)))
    return out


def by_a_name(data: CaseData, p: AssumptionParams, calls: bool = False) -> bool:
    """Whether the party the claim writes as an account is, or may be, written by a name the
    export shows ("Alex Sokolov"). A number, a user id or "@northstar" is that account alone; a
    person's name found on one account may be on another number of theirs too. For an account the
    model gave, the claim may have written the name shown on it. With `calls`, an account on a
    phone app is read as its number, which is that account alone (overseer ruling on #304)."""

    def a_name(x: str | None) -> bool:
        return bool(x) and any(c.isalpha() for c in x) and not x.strip().startswith("@")

    held = [a for a in data.accounts.values() if not name_only(a.key)]
    if any(
        a_name(h) and not any(bare_key(a.app, h) == bare_key(a.app, a.identifier) for a in held)
        for h in p.handles
    ):
        return True
    return any(
        name_only(a.key)
        or (a_name(a.display_name) and not (calls and (a.key[0] == "tel" or names_no_app({a.app}))))
        for x in p.account_ids
        if (a := data.accounts.get(x)) is not None
    )


def untied_rows(
    data: CaseData,
    p: AssumptionParams,
    ids: tuple[set[str], set[str]],
    sources: Iterable[str],
    channels: Iterable[str],
    window: TimeWindow,
    *,
    calls: bool,
    first: int | None = None,
    skip: Iterable[str] = (),
) -> list[Row]:
    """The messages, or the calls, on these sources and channels, in the window or undated, between
    one side of the claim and an account no confirmed fact ties to anyone, which the other side may
    have used too. A side given as a number, a user id or an "@name" is that account alone; a
    person, or a party written by a name (`by_a_name`), may have another (overseer ruling on #304,
    (d)), unless an expert said this one is not theirs. An account that may write a side's number
    another way (`other_forms`) may be that side's, unless a confirmed fact makes it someone
    else's. A side a row leaves blank is the phone's own (`may_use`), and a message that names no
    side is with whoever is in its chat; those come last. `first`, 0 or 1, keeps the rows that side
    may have sent or placed."""
    wanted, on, done = set(sources), list(channels), set(skip)
    pids: list[str | None] = [*p.person_ids, *([None] if p.account_ids or p.handles else [])]
    persons = {i for i, who in enumerate(pids) if who or by_a_name(data, p, calls)}
    tied, rejected, everyone = tied_people(data), rejected_links(data), ids[0] | ids[1]
    loose = {a.id for a in data.accounts.values() if not tied.get(a.key)}
    free = loose - everyone
    # each side's accounts, and those that may write one of its numbers another way
    wide = [
        ids[i] | {a for a in more if (data.accounts[a].key, *pids[i : i + 1]) not in rejected}
        for i, more in enumerate(_spellings(data, ids))
    ]
    rows_for = calls_for_accounts if calls else messages_for_accounts
    # read again for each set of ties: a check also reads the case without a doubtful link
    k = ("untied rows", calls, frozenset(loose))
    nobodys = keep(data, k, lambda: _nobodys(data, loose, calls))
    pool = {r.id: r for r in [*rows_for(data, wide[0] | wide[1]), *nobodys]}
    found = [
        r
        for r in pool.values()
        if r.id not in done
        and r.source_id in wanted
        and (r.ts_utc is None or in_window(r.ts_utc, window))
        and (channel_ok(r, on) or channel_maybe(r, on))
        and (not calls or kind_ok(r, p.call_kinds) or kind_maybe(r, p.call_kinds))
        and not involves_all(r, list(ids))
    ]
    phones = _phones(data, [r for r in found if incomplete(r)], calls)
    chats = {} if calls else _in_chats(data, [r for r in found if _names_none(r)])

    def may_be(accounts: set[str], side: int) -> set[str]:
        """Those of the accounts that may be this side's: its own in any spelling, and those
        nobody is tied to."""
        who = pids[side]
        return {
            a
            for a in accounts
            if a in wide[side]
            or (
                side in persons
                and a in free
                and (who is None or (data.accounts[a].key, who) not in rejected)
            )
        }

    def silent(r: Row, side: int) -> bool:
        """Whether the side a row leaves blank, its phone's own, may be this side: its phone's
        line may write this side's number too."""
        device = phones.get(r.id)
        number = ids[side] | (wide[side] & own_lines(data, device))
        return may_use(data, device, pids, side, number)

    def holds(r: Row) -> bool:
        either = not r.side_sure or bool(r.same_line)
        on = {r.sender, *r.recipients, *r.same_line} - {None}
        for x in (0, 1) if first is None else (first,):  # the side that sent it, or may have
            if r.id in chats:  # written on the phone by one side, or by the other in its chat
                for own, way in ((x, "incoming"), (1 - x, "outgoing")):
                    theirs = may_be(chats[r.id] - ids[1 - own], 1 - own)
                    if r.direction != way and theirs and silent(r, own):
                        return True
                continue
            frm, to = may_be(on, x), may_be(on, 1 - x)
            got = {*r.recipients, *r.same_line}
            for sent, rest in ((frm, to), (to, frm)) if either else ((frm, to),):
                y = 1 - x if sent is frm else x
                blank = incomplete(r) and silent(r, y)
                if r.sender in sent and ((rest & got) - {r.sender} or blank or r.more_receivers):
                    return True
                blank = incomplete(r) and silent(r, 1 - y)
                if r.sender is None and blank and rest & got:
                    return True
        return False

    return sorted((r for r in found if holds(r)), key=lambda r: (_names_none(r), r.id))


def _spellings(data: CaseData, ids: tuple[set[str], set[str]]) -> list[set[str]]:
    """For each side, the accounts not its own that may write one of its numbers another way
    (`other_forms`), less those a confirmed fact makes someone else's. One may be the other side's:
    a phone's line that is Reyes's may be the "2125550111" the claim names beside Reyes, and a
    record that leaves that line blank says no less than one that writes it (`other_form_rows`)."""
    out = []
    for own in ids:
        forms = other_forms(data, {data.accounts[x].key for x in own}) - own
        out.append(forms - confirmed_others(data, forms, own))
    return out


def _by_line(
    data: CaseData, rows: Sequence[Row], ids: tuple[set[str], set[str]]
) -> tuple[list[Row], list[Row], list[Row]]:
    """The rows each line of `untied_line` names: those that store an account, those that store
    none in a chat of an account nobody is tied to, and those that store none in a chat whose
    every other account is confirmed as someone's: one there may write a side's number another
    way."""
    bare, tied = [r for r in rows if _names_none(r)], tied_people(data)
    chats, own = _in_chats(data, bare), ids[0] | ids[1]
    open_ = {
        i for i, on in chats.items() if any(not tied.get(data.accounts[a].key) for a in on - own)
    }
    return (
        [r for r in rows if not _names_none(r)],
        [r for r in bare if r.id in open_],
        [r for r in bare if r.id not in open_],
    )


def _names_none(r: Row) -> bool:
    """Whether no account at all is stored on a row."""
    return not r.accounts and not r.same_line


def _in_chats(data: CaseData, rows: Iterable[Row]) -> dict[str, set[str]]:
    """The accounts in each message's chat, less the phone's own: whom it may have been with."""
    on: dict[str, set[str]] = {}
    chat = dict(
        data.conn.execute(
            "SELECT id, thread_id FROM messages WHERE id IN (SELECT value FROM json_each(?))",
            (json.dumps([r.id for r in rows]),),
        )
    )
    for tid, aid in data.conn.execute(
        "WITH t(id) AS (SELECT value FROM json_each(?))"
        " SELECT DISTINCT thread_id, sender_account_id FROM messages WHERE thread_id IN t"
        " UNION SELECT m.thread_id, r.account_id FROM messages m JOIN message_recipients r"
        " ON r.message_id = m.id WHERE m.thread_id IN t",
        (json.dumps(sorted(set(chat.values()))),),
    ):
        if aid in data.accounts and not data.accounts[aid].is_owner:
            on.setdefault(tid, set()).add(aid)
    return {rid: on.get(tid, set()) for rid, tid in chat.items()}


def untied_cited(
    data: CaseData, rows: Sequence[Row], ids: tuple[set[str], set[str]], op: str = "le"
) -> list[Row]:
    """The rows with a number nobody is tied to that a result held open by them cites: for
    "exactly" every one, since an expert who accepts the count must dismiss each other row it names
    (rule 2d). No row accepted or dismissed settles any other, so it cites those its lines list."""
    if op == "eq":
        return list(rows)
    named, bare, spelled = _by_line(data, rows, ids)
    return [*named[:SIDELESS_SHOWN], *bare[:SIDELESS_SHOWN], *spelled]


def _nobodys(data: CaseData, loose: set[str], calls: bool) -> list[Row]:
    """The messages, or the calls, that two accounts no confirmed fact ties to anyone may have
    exchanged: one of them, or no account, sent it, and one of them is among its receivers, or its
    receivers are not all stored. Another receiver who is known takes nothing away. The messages
    are picked in the database: on a large phone most are not such."""
    if calls:
        return calls_for_accounts(data, loose)
    known = json.dumps(sorted(data.accounts.keys() - loose))
    picked = data.conn.execute(
        "WITH known(id) AS (SELECT value FROM json_each(?))"
        " SELECT m.id FROM messages m WHERE coalesce(m.sender_account_id, '') NOT IN known"
        " AND (NOT EXISTS (SELECT 1 FROM message_recipients r WHERE r.message_id = m.id)"
        " OR EXISTS (SELECT 1 FROM message_recipients r WHERE r.message_id = m.id"
        " AND r.account_id NOT IN known)"
        " OR m.id IN (SELECT value FROM json_each(?)))",
        (known, json.dumps(sorted(data.more_receivers))),
    )
    return messages_by_id(data, [i for (i,) in picked])


def _phones(data: CaseData, rows: Iterable[Row], calls: bool) -> dict[str, str | None]:
    """The phone each row is from: its own or its chat's, or the only one of its source."""
    rows = list(rows)
    table = "calls c" if calls else "messages c JOIN threads t ON t.id = c.thread_id"
    own = dict(
        data.conn.execute(
            f"SELECT c.id, {'c' if calls else 't'}.device_id FROM {table}"  # noqa: S608
            " WHERE c.id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(r.id for r in rows)),),
        )
    )
    on: dict[str, list[str]] = {}
    for did, sid in data.conn.execute("SELECT id, source_id FROM devices"):
        on.setdefault(sid, []).append(did)
    alone = {sid: found[0] for sid, found in on.items() if len(found) == 1}
    return {r.id: own.get(r.id) or alone.get(r.source_id) for r in rows}


def untied_line(
    data: CaseData, rows: Sequence[Row], ids: tuple[set[str], set[str]], what: str, party: Party
) -> str:
    """What holds a count or an absence open on such rows, and what an expert can do about it;
    first where the case gives a name of `party` for one of the accounts (`Party.also`)."""
    tied, own = tied_people(data), ids[0] | ids[1]
    named, bare, spelled = _by_line(data, rows, ids)
    chats = _in_chats(data, [*bare, *spelled])

    def loose(accounts: Iterable[str]) -> set[Key]:
        found = (data.accounts.get(x) for x in accounts if x not in own)
        return {a.key for a in found if a is not None and not tied.get(a.key)}

    def line(held: Sequence[Row], keys: set[Key], no_side: bool) -> str:
        one = len(held) == 1
        n, so = f"{len(held)} {what[:-1] if one else what}", "it" if one else "they"
        who = first_few([fmt_key(k) for k in sorted(keys)])
        said = f"{n} {'is' if one else 'are'} with {who}"
        if no_side:
            n = f"{len(held)} message{'' if one else 's'}"
            where = "a chat" if len({frozenset(chats[r.id]) for r in held}) == 1 else "chats"
            said = f"{n} in {where} with {who} store{'s' if one else ''} no sender and no receiver"
        return (
            f"{said}. No confirmed link says who used "
            f"{'that account' if len(keys) == 1 else 'those accounts'}, so {so} may be between the "
            f"two: {first_few([r.id for r in held], SIDELESS_SHOWN)}. "
        )

    def another_way() -> str:
        """The messages with no side in a chat of a side's number in another spelling that a
        confirmed fact ties to someone: no line says that nobody is."""
        more = set().union(*_spellings(data, ids))
        on = {data.accounts[x].key for r in spelled for x in chats[r.id] & more}
        return (
            f"{len(spelled)} messages name no sender or no receiver and are in a chat with"
            f" {first_few([fmt_key(k) for k in sorted(on)])}, whose number may be a party's in"
            " another form, so they may be between the two: "
            + ", ".join(r.id for r in spelled)
            + ". "
        )

    keys = loose(x for r in named for x in r.accounts | set(r.same_line))
    silent = loose(x for r in bare for x in chats[r.id])
    given = replace(party, also={k: v for k, v in party.also.items() if k in keys | silent})
    return (
        "".join(f"{said}. " for said in also_lines(given))
        + (line(named, keys, False) if named else "")
        + (line(bare, silent, True) if bare else "")
        + (another_way() if spelled else "")
        + (
            "To settle this, an expert says under People and accounts whose "
            + ("it is" if len(keys | silent) == 1 else "they are")
            if keys | silent
            else ""
        )
    ).removesuffix(". ")


def rejected_links(data: CaseData) -> set[tuple[Key, str]]:
    """The accounts and people an expert said do not go together."""
    return {
        (data.accounts[aid].key, pid)
        for aid, pid in data.conn.execute(
            "SELECT account_id, person_id FROM identity_links WHERE status = 'rejected'"
        )
        if aid in data.accounts
    }


def message_line(data: CaseData, row: Row, why: str) -> str:
    """One such message: its record and time, and why it may be the one described."""
    return (
        f"The message {row.id} at {local_str(data, row)} holds the words too, and {why}, so it "
        "may be the message described"
    )

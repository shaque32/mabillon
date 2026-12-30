"""Records the claim may mean that a check's own search passes over: calls on another app when the
claim names none, calls and messages in another phone's log, and messages with a number or account
no confirmed fact ties to anyone. Such a record never settles a claim by itself. It keeps a check
from contradicting one, and the detail names it."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from core.audit.checks._common import (
    CALL_CHANNEL,
    CaseData,
    Key,
    Row,
    calls_for_accounts,
    channel_ok,
    fmt_key,
    in_window,
    incomplete,
    involves_all,
    local_str,
    namespace,
    other_form_rows,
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
    between: bool  # both sides are on it; otherwise only a number written another way
    placed: int | None  # the side its phone's log says placed it, or None
    direction: str | None


def calls_elsewhere(
    data: CaseData,
    p: AssumptionParams,
    keys: tuple[set[Key], set[Key]],
    ids: tuple[set[str], set[str]],
    sources: Iterable[str],
    apps: set[str],
    window: TimeWindow,
) -> list[OtherCall]:
    """The calls in the window, or undated, that are or may be between the two sides and that a
    search of `sources` and `apps` does not read: on another app, when the claim names none, and on
    a phone in the case the claim does not name. With one party, `keys[1]` and `ids[1]` are the
    searched phone's own lines."""
    wanted, phones = set(sources), set(p.device_ids)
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
    rows = {r.id: r for r in [*pool, *(r for r in formed if of_interest(r))]}
    seen = {r.id for r in formed}
    logged = _logged(data, rows)
    out = []
    for i, r in sorted(rows.items()):
        device, direction = logged[i]
        if read(r, device):
            continue
        at = (1 if device in phones else None) if one_party else phone_side(data, device, pids)
        both = involves_all(r, list(wide))
        if at is not None and incomplete(r):
            # a log that leaves the phone's own side blank names the other side alone
            both = bool(r.accounts) and r.accounts <= wide[1 - at]
        if not both and i not in seen:
            continue
        placed = None
        if both and at is not None:
            other = wide[1 - at]
            if direction == "outgoing" and (not r.recipients or set(r.recipients) & other):
                placed = at
            elif direction in ("incoming", "missed") and (r.sender is None or r.sender in other):
                placed = 1 - at
        out.append(OtherCall(r, both, placed, direction))
    return out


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
    by = f", {labels[c.placed]} placed it" if c.placed is not None else ""
    maybe = "" if c.between else ", with a number written another way that may be a party's"
    return (
        f"{r.id} on {app} in {r.source_id} at {local_str(data, r)}, {length}, logged "
        f"{c.direction or 'unknown'!r}{by}{maybe}"
    )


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
    person of the claim is missing, and one in the log of a phone the claim does not name."""
    tied, wanted, done = tied_people(data), set(sources), set(skip)
    phone = {
        a.key
        for a in data.accounts.values()
        if a.device_id is not None and a.device_id in p.device_ids
    }
    out = []
    for r in with_words:
        if (
            r.id in done
            or not channel_ok(r, p.channels)
            or not (r.ts_utc is None or in_window(r.ts_utc, window))
            or two_texts(r)
            or not sentence_aligned(p.quoted_text or "", r.text or "")
        ):
            continue
        on = [data.accounts[x] for x in r.accounts if x in data.accounts]
        other = r.source_id not in wanted
        # a claim about one phone means a message with one of that phone's accounts on it
        if other and phone and not any(a.key in phone for a in on) and not incomplete(r):
            continue
        missing = [i for i, ids in enumerate(party_ids) if not r.accounts & ids]
        every = set().union(*party_ids) if party_ids else set()
        loose = [a for a in on if a.id not in every and not tied.get(a.key)]
        if any(i >= len(p.person_ids) for i in missing):
            continue  # a party written as an account is that account alone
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
        out.append((r, " and ".join(why)))
    return out


def message_line(data: CaseData, row: Row, why: str) -> str:
    """One such message: its record and time, and why it may be the one described."""
    return (
        f"The message {row.id} at {local_str(data, row)} holds the words too, and {why}, so it "
        "may be the message described"
    )

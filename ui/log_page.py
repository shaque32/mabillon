"""Audit log (/log): who did what in the case, when, and the reason given, newest first.

Entries that are one step share a row, which opens to each entry as the log stores it: its
number, its exact time, its data, its own hash and the hash before it. ui/log_steps.py says what
is one step, names what the entries hold by id and searches them; ui/log_words.py has the
sentences; ui/log_rows.py draws a row; this module draws the page around them.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import datetime
from itertools import groupby
from typing import NamedTuple

from core.report.fmt import e, q, typed
from core.report.html import audit_log_summary
from core.review import audit_log
from ui import log_steps as L
from ui import parts as k
from ui.icons import icon
from ui.log_rows import Rows, numbers, printed
from ui.log_steps import Entry, Step
from ui.pages import Page, link

NEWEST = 200  # the entries a page prints before it offers the older ones
NEARLY = 50  # with no more than these left over, they are printed too
MANY = 2000  # entries on one page that take a browser a while


class _Asked(NamedTuple):
    """What the address asks for."""

    find: str = ""  # what was typed in the find box
    views: bool = False  # with the pages opened, which are entries too
    before: int = 0  # only what is older than this entry: the pages after the first
    all: bool = False  # every entry on one page

    def address(self, **other: object) -> str:
        """The address of this page with these changed."""
        a = self._replace(**other)
        held = {
            "q": a.find,
            "views": "1" if a.views else "",
            "before": str(a.before or ""),
            "all": "1" if a.all else "",
        }
        return link("/log", **{name: v for name, v in held.items() if v})

    def link(self, **other: object) -> str:
        """The same, escaped for an attribute."""
        return e(self.address(**other))


def log_page(
    conn: sqlite3.Connection,
    page: Page,
    show_all: bool,
    show_views: bool = False,
    find: str = "",
    before: int = 0,
) -> str:
    """The page for one address (_Asked)."""
    summary = audit_log_summary(conn)
    log, jobs = L.entries(conn), L.jobs(conn)
    asked = _Asked(find.strip() if log else "", show_views, before, show_all)
    names = L.CaseNames(conn, log)
    found = L.find(conn, log, names, asked.find) if asked.find else None
    # an entry asked for by its number or its hash is shown, a page opened or not
    named = found is not None and found.kind not in ("claim", "words")
    within = found.hits if found else log
    listed = [x for x in within if named or show_views or not x.view]
    steps = L.steps(listed, jobs, apart=found is not None)
    shown, older = _newest(steps, asked)
    # one entry asked for by its number or its hash is open on the page
    opened = found is not None and found.kind in ("entry", "hash")
    rows = Rows(conn, log, names, jobs, shown, every=asked.all, opened=opened)
    over = _found(found, asked, names, len(listed), log, summary) if found else _lead(asked)
    body = (
        _head(conn, summary)
        + _filter(log if named else within, asked, named)
        + over
        + _card(rows, shown, asked, bool(steps))
        + _more(steps, shown, older, asked)
        + _foot()
    )
    return page.wrap("Audit log", f"<div class='pg-log'>{body}</div>")


# ---------------------------------------------------------------- the top of the page


def _head(conn: sqlite3.Connection, summary: dict) -> str:
    n = summary["entries"]
    if summary["chain_ok"]:
        stands = (
            k.state(f"<span class='lg-ok'>{icon('check-ring')}The log is intact</span>")
            + "<p class='lg-proof'>Checked as this page opened: no changed, missing or moved entry "
            f"found among its {k.count(n, 'entry', 'entries')}.</p>"
        )
    else:  # any page of a broken case sends the reader to Cases first (ui/app.py)
        first, what_to_do = audit_log.first_break(conn), audit_log.BLOCKED
        where = f" The first entry that does not fit is entry {first}." if first else ""
        stands = (
            "<div class='flash err lg-broken' role='alert'><p><strong>The log is not intact: its "
            "hash chain failed verification.</strong> The log was changed outside Mabillon."
            f"{where}</p><p>{e(what_to_do[0].upper() + what_to_do[1:])}</p></div>"
        )
    tabs = (("/log", "Audit log"), ("/activity", "Examiner activity"))
    return k.head(
        "Audit log",
        "Who did what in this case, when, and the reason given. No entry can be edited here.",
        stands + _covers(n, summary["last_hash"]),
        under=k.tabs("Related pages", tabs, "/log"),
    )


def _covers(n: int, last_hash: str) -> str:
    """What the check of the log covers and what it cannot show, in one fold."""
    checked = (
        "every entry fits its own hash and the entry before it;",
        "the log still holds every entry that Mabillon noted in a separate file beside the case, "
        "one each time the case opened or a report was made;",
        "every decision on a record, and its reason, is stored in the case as the log has it.",
    )
    ticks = "".join(f"<li>{icon('check')}<span>{line}</span></li>" for line in checked)
    newest = (
        f"<p>Newest entry: {n}, hash <span class='mono'>{e(last_hash)}</span>. Opening a page adds "
        "an entry, so this one changes as you look around.</p>"
        if n
        else ""
    )
    return (
        "<details class='lg-more'><summary>What this check covers, and what it cannot show"
        "</summary><div class='lg-help'>"
        "<p>Each entry is stored with a hash: a code worked out from everything in the entry and "
        "from the hash of the entry before it. Change, remove or move an entry, and the hashes "
        "after it no longer fit. Each time a page of this case opens, Mabillon checks that:</p>"
        f"<ul class='k-ticks'>{ticks}</ul>"
        "<p>If one of these fails, the case closes and cannot be reviewed or reported.</p>"
        "<p><b>What it cannot show:</b> entries added after the newest note in that file and cut "
        "off again before the next one, or a change by someone who rewrote both the case and that "
        "file. It also says nothing about whether a step was right.</p>"
        "<p><b>To check further back,</b> use a report you saved: its Audit log section prints the "
        "last hash the log had then. Paste that hash into Find below. If the entry it belongs to "
        f"is still here, nothing up to that entry has changed since.</p>{newest}</div></details>"
    )


def _filter(within: list[Entry], asked: _Asked, named: bool) -> str:
    """With the pages opened or without, and the box that finds. named: the search named its
    entry, so neither list is the one on the page and both links go to the whole log."""
    base = _Asked() if named else asked._replace(before=0)
    steps = sum(not x.view for x in within)

    def seg(words: str, n: int, views: bool) -> str:
        here = " aria-current='true'" if views is asked.views and not named else ""
        return f"<a href='{base.link(views=views)}'{here}>{words} {n:,}</a>"

    box = k.find(
        "/log",
        "Find in the log",
        asked.find,
        "Claim, words, entry number",
        keep=(("views", "1"),) if asked.views else (),
    )
    return (
        "<div class='k-filter'><nav class='k-seg' aria-label='What to list'>"
        f"{seg('Steps', steps, False)}{seg('With pages opened', len(within), True)}</nav>"
        f"<div class='end lg-find'>{box}</div></div>"
    )


def _lead(asked: _Asked) -> str:
    long = (
        " How long each page was open is under <a href='/activity'>Examiner activity</a>."
        if asked.views
        else ""
    )
    return (
        f"<h2 class='vh'>{_what(asked)}</h2><p class='lg-lead'>{_from(asked)}Newest first. Steps "
        f"taken together share a row. Open it to see each entry as it is stored.{long}</p>"
    )


def _what(asked: _Asked) -> str:
    return "Steps and pages opened" if asked.views else "Steps"


def _from(asked: _Asked) -> str:
    """On a page after the first: where it starts, and the way back."""
    if not asked.before:
        return ""
    return (
        f"This page starts before entry {asked.before}. "
        f"<a href='{asked.link(before=0)}'>Back to the newest</a>. "
    )


# ---------------------------------------------------------------- what a search found


def _found(
    f: L.Found, asked: _Asked, names: L.CaseNames, n: int, log: list[Entry], summary: dict
) -> str:
    """The heading over what a search found: how it was read, and the way back to the list."""
    every = "Show all" if asked.views else "Show all steps"
    back = f"<a href='{_Asked(views=asked.views).link()}'>{every}</a>"
    words = " ".join(asked.find.split())
    words = f"“{typed(words.strip(L.QUOTES) or words)}”"
    if not n:
        return _nothing(f, asked, names, log, words, back)
    one, first, last = n == 1, f.hits[0].seq, f.hits[-1].seq
    of = f"{n:,} of {sum(asked.views or not x.view for x in log):,} "
    of += "entries" if asked.views else "steps"
    if f.kind == "claim":
        title = f"{of} {'is' if one else 'are'} about {names.claim(f.claim)}"
        line = q(text) if (text := names.words(f.claim)) else ""
    elif f.kind == "words":
        title = f"{of} {'holds' if one else 'hold'} {'the words ' if f.apart else ''}{words}"
        apart = f"No {'entry' if asked.views else 'step'} holds them side by side. "
        line = (
            f"{_not_a_name(asked.find, log)}{apart if f.apart else ''}Looked in what each step "
            "says, the reasons given and the data stored with it."
        )
    elif f.kind == "hash":
        title = f"This is the hash of entry {first}"
        line = (
            f"The entry is still here, so nothing up to entry {first} has changed since that hash "
            "was printed."
            if summary["chain_ok"]
            else "The log failed its check, so finding the entry here proves nothing."
        )
    elif f.kind == "held":
        title = f"{k.count(n, 'entry holds', 'entries hold')} this hash"
        stored = "the entry stores" if one else "these entries store"
        line = f"It is no entry's own hash: it is in what {stored}, such as a file's hash."
    elif one:
        title = f"Entry {first}"
        near = f"{max(1, first - 5)}-{min(log[-1].seq, first + 5)}"
        line = (
            f"<a href='{_Asked(near).link()}'>See the entries around it</a>, or <a href='"
            f"{_Asked(f'"{first}"').link()}'>find the number {first} in what the entries hold</a>."
        )
    else:
        title = numbers(first, last)
        line = "Newest first. Open a row to see the entry as it is stored."
    line = f"{_from(asked)}{line}{_in_requests(f, asked)}"
    return f"<div class='lg-found'>{k.group(f'<span>{title}</span>', line=line, end=back)}</div>"


def _in_requests(f: L.Found, asked: _Asked) -> str:
    """The requests to the cloud model that hold the words, and its answers: how many, with the
    way to list them."""
    held, ways = [], []
    for n, one, of, action in (
        (f.sent, "request", " to the cloud model", L.CLOUD[0]),
        (f.received, "answer", " from it" if f.sent else " from the cloud model", L.CLOUD[1]),
    ):
        if n:
            held.append(k.count(n, one) + of)
            listed = _Asked(f"{action} {asked.find}", asked.views).link()
            ways.append(f"<a href='{listed}'>the {one if n == 1 else one + 's'}</a>")
    if not held:
        return ""
    hold = "holds" if f.sent + f.received == 1 else "hold"
    return (
        f" Not listed here: {k.listed(held)} that {hold} {'the words' if f.apart else 'it'}. "
        f"List {' or '.join(ways)}."
    )


def _not_a_name(find: str, log: list[Entry]) -> str:
    """What to say of a search that looks like an entry's number or its hash, and is neither."""
    text = find.lstrip("#").lower()
    if text.isdecimal():
        return f"No entry has this number: the newest is entry {log[-1].seq}. "
    if len(text) >= 8 and all(c in "0123456789abcdef" for c in text):
        return "To look for a hash, paste all 64 characters of it. "
    return ""


def _nothing(
    f: L.Found, asked: _Asked, names: L.CaseNames, log: list[Entry], words: str, back: str
) -> str:
    """Nothing to list: what was looked in, and what else to try."""
    if f.kind == "held":
        title = "No entry has this hash"
        line = (
            "Check that all 64 characters were pasted. If they were, the report is from another "
            "case or another copy of this one, or the log was rewritten after it."
        )
    elif f.kind == "range":
        title, line = "No entry has these numbers", f"The newest is entry {log[-1].seq}."
    elif f.kind == "claim":
        title, line = f"No step is about {names.claim(f.claim)}", ""
    else:
        title = f"No step holds {words}"
        line = (
            f"{_not_a_name(asked.find, log)}Looked in what the "
            f"{k.count(sum(not x.view for x in log), 'step')} say, the reasons given and the data "
            "stored with them. A claim is found by its name, an entry by its number."
        )
    line += _in_requests(f, asked)
    if pages := sum(x.view for x in f.hits):
        matched = k.count(pages, "page opened matches", "pages opened match")
        them = "it" if pages == 1 else "them"
        line += f" {matched}: <a href='{asked.link(views=True)}'>list {them}</a>."
    return f"<div class='lg-none'>{k.empty(title, line.strip(), f'<p>{back}</p>')}</div>"


# ---------------------------------------------------------------- the list


def _size(steps: Iterable[Step]) -> int:
    return sum(len(printed(s)) or 1 for s in steps)


def _newest(steps: list[Step], asked: _Asked) -> tuple[list[Step], bool]:
    """The steps this page prints, newest first, and whether older ones are left."""
    rest = [s for s in steps if not asked.before or s.last < asked.before]
    if asked.all:
        return rest, False
    printed = 0
    for i, s in enumerate(rest):
        if printed >= NEWEST and _size(rest[i:]) > NEARLY:
            return rest[:i], True
        printed += _size((s,))
    return rest, False


def _card(rows: Rows, shown: list[Step], asked: _Asked, any_: bool) -> str:
    if not shown and asked.find and not any_:
        return ""  # the search says itself that it found nothing (_nothing)
    if not shown:
        newest = f"<p><a href='{asked.link(before=0)}'>Back to the newest</a></p>"
        views = f"<p><a href='{asked.link(views=True)}'>Show the pages opened</a></p>"
        return (
            k.empty(f"Nothing here is older than entry {asked.before}", "", newest)
            if any_
            else k.empty(
                "No step has been taken in this case yet",
                "A file you add, an audit and each decision you make will be a row here.",
                "" if asked.views else views,
            )
        )
    out: list[str] = []
    for day, taken in groupby(map(rows.row, shown), key=lambda r: r.day):
        zone = f"This computer's time ({_zone(day)})" if day else ""
        if zone and not out:
            zone += ", with UTC under it. Not the phones' time."
        name = f"{day:%A, %B} {day.day}, {day.year}" if day else "A time Mabillon cannot read"
        out.append(
            f"<div class='lg-band'><h3 class='lg-day'>{name}</h3><p class='lg-zone'>{e(zone)}</p>"
            f"</div><ol class='lg-list' role='list'>{''.join(r.html for r in taken)}</ol>"
        )
    return f"<section class='lg-card' aria-label='{_what(asked)}'>{''.join(out)}</section>"


def _zone(at: datetime) -> str:
    """ "EST, UTC-05:00"; the offset alone where the zone has no short name."""
    name, offset = at.tzname() or "", f"UTC{at:%z}"
    offset = f"{offset[:6]}:{offset[6:8]}"
    if name == "UTC" or name[:1] in ("", "+", "-"):
        return "UTC" if offset == "UTC+00:00" else offset
    return f"{name}, {offset}"


def _more(steps: list[Step], shown: list[Step], older: bool, asked: _Asked) -> str:
    """Under a list that is not, or need not be, every step on one page: the older ones, how many
    it holds, and all of them at once."""
    what = "entries" if asked.views else "steps"
    n, here = (sum(len(s.entries) for s in x) for x in (steps, shown))
    if asked.all:
        if _size(steps) <= NEWEST + NEARLY:
            return ""
        newest = f"<a href='{asked.link(all=False)}'>Show the newest only</a>"
        return f"<div class='lg-older'><p>All {n:,} {what} are on this page. {newest}.</p></div>"
    if not older and not asked.before:
        return ""
    next_ = k.button(asked.address(before=shown[-1].last), f"Older {what}") if older else ""
    every = f"<a href='{asked.link(before=0, all=True)}'>Show all {n:,} on one page</a>."
    slow = " That page is long and takes a while to open." if n > MANY else ""
    return (
        f"<div class='lg-older'>{next_}<p>{here:,} of {n:,} {what} are on this page. {every}{slow}"
        "</p></div>"
    )


def _foot() -> str:
    # id=flags: One claim and saved links point at the flags summary that stood here
    return (
        "<div class='k-read lg-foot'>"
        "<p><b>To correct a decision,</b> change it on its claim. The log keeps both.</p>"
        "<p><b>To hand this over,</b> <a href='/report'>save the report</a>: it prints every step "
        "an examiner took, with the reasons.</p>"
        "<p id='flags'><b>To share your flags as counts,</b> use the download in "
        "<a href='/help#flags'>Help</a>.</p></div>"
    )

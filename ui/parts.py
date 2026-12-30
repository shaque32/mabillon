"""The parts pages are made of, as HTML (their look: ui/css/parts.py).

One function for each part, so a page's head, a fold, a limit or a field is written the same way
wherever it stands. Every argument whose name is `words`, `title`, `line`, `body` or the like is
HTML, already escaped by its caller: the tool's own words through e(), source text through q()
(core/report/fmt.py), a typed name through typed(), a typed reason through said(). An argument
named `id`, `href` or `label` is plain text and is escaped here.

A form that records something is never written here: Page.form (ui/pages.py) writes it, with its
token and its guard against the Enter key. find() writes one that only reads.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from core.enrich.local_time import parse_utc
from core.report.fmt import e, q
from ui.icons import icon
from ui.records import MONTHS, UNREAD, here


def _attr(name: str, text: str) -> str:
    """ " id='files'", or nothing when there is no value."""
    return f" {name}='{e(text)}'" if text else ""


# ---------------------------------------------------------------- the top of a page


def head(
    title: str,
    purpose: str = "",
    stands: str = "",
    *,
    back: str = "",
    acts: str = "",
    under: str = "",
    small: bool = False,
) -> str:
    """A page's top: the way back (and its pager), the title with what else can be done beside
    it, what the page is for, then how things stand with the page's one solid button (state()).
    under: anything between the purpose and the state, such as tabs(). small: a title that is a
    sentence (a claim's words, a question) rather than a page's name."""
    h1 = f"<h1{' class=small' if small else ''}>{title}</h1>"
    return (
        "<header class='k-head'>"
        + (f"<div class='k-back'>{back}</div>" if back else "")
        + f"<div class='k-title'>{h1}{f"<div class='k-acts'>{acts}</div>" if acts else ''}</div>"
        + (f"<p class='k-purpose'>{purpose}</p>" if purpose else "")
        + under
        + stands
        + "</header>"
    )


def state(words: str, action: str = "", *, more: str = "", you: bool = False) -> str:
    """How things stand, in words, with the page's one solid button beside it. you: it waits on
    the examiner, so a ring stands before it. more: a quieter line after the words."""
    return (
        f"<div class='k-state'><p{' class=k-you' if you else ''}>{words}</p>"
        + (f"<small>{more}</small>" if more else "")
        + action
        + "</div>"
    )


def back(href: str, words: str) -> str:
    """The link to the page this one was opened from."""
    return f"<a href='{e(href)}'>{icon('back')}{words}</a>"


def pager(where: str, before: str | None, after: str | None, what: str) -> str:
    """Previous, where you are, next. before, after: the addresses, None at either end. what:
    what each step moves to, for a screen reader ("claim")."""

    def step(href: str | None, name: str, way: str) -> str:
        if href is None:
            return f"<span class='step' aria-hidden='true'>{icon(way)}</span>"
        return f"<a class='step' href='{e(href)}' aria-label='{e(name)}'>{icon(way)}</a>"

    return (
        f"<span class='k-pager'>{step(before, f'Previous {what}', 'left')}{where}"
        f"{step(after, f'Next {what}', 'right')}</span>"
    )


def button(href: str, words: str, primary: bool = False) -> str:
    """A link drawn as a button: it opens a page and changes nothing. One on a page is primary."""
    return f"<a class='button{' primary' if primary else ''}' href='{e(href)}'>{words}</a>"


def tabs(label: str, pages: Iterable[tuple[str, str]], here: str) -> str:
    """Sister pages as tabs: (address, name) for each, the open one marked."""
    return (
        f"<nav class='k-tabs' aria-label='{e(label)}'>"
        + "".join(
            f"<a href='{e(href)}'{' aria-current=page' if href == here else ''}>{words}</a>"
            for href, words in pages
        )
        + "</nav>"
    )


# ---------------------------------------------------------------- lists, facts and notices


def group(
    title: str,
    count: object = None,
    line: str = "",
    *,
    end: str = "",
    id: str = "",
    you: bool = False,
) -> str:
    """The heading over a list: what it holds, how many (you: that many wait on the examiner),
    a link at the right, and one line."""
    n = f"<span class='ct{' you' if you else ''}'>{e(count)}</span>" if count is not None else ""
    return (
        f"<div class='k-gh'><h2{_attr('id', id)}>{title}</h2>{n}"
        + (f"<span class='end'>{end}</span>" if end else "")
        + (f"<p>{line}</p>" if line else "")
        + "</div>"
    )


def fold(title: str, body: str, *, count: object = None, open: bool = False, id: str = "") -> str:
    """One thing that folds: its title says what is inside, and how many."""
    small = f" <small>{e(count)}</small>" if count is not None else ""
    return (
        f"<details{_attr('id', id)}{' open' if open else ''}><summary>{title}{small}</summary>"
        f"<div class='in'>{body}</div></details>"
    )


def folds(*each: str) -> str:
    """Folds (fold()) in one card; nothing when there are none."""
    rows = "".join(each)
    return f"<div class='k-folds'>{rows}</div>" if rows else ""


def facts(pairs: Iterable[tuple[str, str]], cls: str = "") -> str:
    """Names of things at the left, the things at the right."""
    rows = "".join(f"<dt>{name}</dt><dd>{what}</dd>" for name, what in pairs)
    return f"<dl class='k-facts{f' {cls}' if cls else ''}'>{rows}</dl>"


def wide(table: str, name: str) -> str:
    """A table that can be wider than its box: the box scrolls, with the arrow keys too. name:
    what the table holds, for a screen reader. Plain text. A group and no region: a page can hold
    several of one name, and a screen reader lists each region as a part of the page."""
    return f"<div class='pl-recs' tabindex='0' role='group' aria-label='{e(name)}'>{table}</div>"


def made_by(tool: str | None, version: str | None) -> str:
    """The tool that wrote an imported file, and its version, each as the file states it. Many
    files state only the tool, and some state neither."""
    return " ".join(q(x) for x in (tool, version) if x) or "Not stated"


def limit(words: str, mark: str = "info") -> str:
    """A limit that stays in view beside what it limits: never in a fold."""
    return f"<div class='k-limit'>{icon(mark)}<span>{words}</span></div>"


def note(words: str, kind: str = "", mark: str = "") -> str:
    """A notice inside a page: "" something to know, "you" something that waits on the examiner,
    "err" a refusal or an error. words: whole elements (<p>, a row of buttons)."""
    mark = mark or {"you": "ring", "err": "x-ring"}.get(kind, "info")
    return f"<div class='k-note{f' {kind}' if kind else ''}'>{icon(mark)}<div>{words}</div></div>"


def empty(title: str, line: str, action: str = "") -> str:
    """Nothing here yet: what this will hold, and the one thing to do."""
    return f"<div class='k-empty'><h2>{title}</h2><p>{line}</p>{action}</div>"


def term(word: str, meaning: str) -> str:
    """A word explained where it stands: its meaning opens under it."""
    return f"<details class='k-term'><summary>{word}</summary><span>{meaning}</span></details>"


def mark(number: int, state: str = "") -> str:
    """A step's mark: its number, filled when it is the one to do ("now"), a check when "done",
    a red edge when it stopped ("stop")."""
    inside = f"{icon('check')}<span class='vh'>Done</span>" if state == "done" else str(number)
    return f"<span class='k-mark{f' {state}' if state else ''}'>{inside}</span>"


def step(number: int, state: str, name: str, body: str, href: str = "") -> str:
    """One row of a list of steps (.k-steps): its mark (mark()), its name as the link that spans
    the row, and what it holds now. No href: the step has no page to open yet."""
    now = " aria-current='step'" if state == "now" else ""
    title = f"<a href='{e(href)}'>{name}</a>" if href else name
    go = f"<span class='go'>{icon('right')}</span>" if href else ""
    return f"<li{now}>{mark(number, state)}<b>{title}</b><div class='f'>{body}</div>{go}</li>"


# ---------------------------------------------------------------- forms


def field(id: str, name: str, control: str, *, help: str = "", error: str = "") -> str:
    """A field: its name, one line of help, the control (whose id is `id`), and what is wrong
    with it."""
    return (
        f"<div class='k-field'><label for='{e(id)}'>{name}</label>"
        + (f"<small>{help}</small>" if help else "")
        + control
        + (refused(error) if error else "")
        + "</div>"
    )


def refused(words: str) -> str:
    """What is wrong with a field, right under it."""
    return f"<p class='k-err' role='alert'>{icon('x-ring')}<span>{words}</span></p>"


def find(
    action: str,
    label: str,
    value: str = "",
    placeholder: str = "",
    *,
    name: str = "q",
    keep: Iterable[tuple[str, str]] = (),
    limit: int = 100,
) -> str:
    """One box that finds: it only reads (a GET), so Enter may send it. keep: the other parts of
    the address the search leaves as they are."""
    hidden = "".join(f"<input type='hidden' name='{e(k)}' value='{e(v)}'>" for k, v in keep)
    return (
        f"<form method='get' action='{e(action)}' class='k-find' role='search'>{hidden}"
        f"<label>{icon('search')}<span class='vh'>{e(label)}</span>"
        f"<input type='search' name='{e(name)}' value='{e(value)}' maxlength='{limit}'"
        f"{_attr('placeholder', placeholder)}></label>"
        "<button type='submit'>Find</button></form>"
    )


# ---------------------------------------------------------------- the plain page


def plain(say: str, note: str = "") -> str:
    """The plain page's finding: one sentence, then what it does not mean or how to read it."""
    return f"<p class='pl-say'>{say}</p>" + (f"<p class='pl-note'>{note}</p>" if note else "")


def closing(*each: str) -> str:
    """The rows at the end of a plain page: a link, a button, or what is kept for the record in
    one fold (ending())."""
    rows = "".join(each)
    return f"<div class='pl-end'>{rows}</div>" if rows else ""


def ending(title: str, body: str, *, id: str = "") -> str:
    """One fold at the end of a plain page."""
    named = _attr("id", id)
    return f"<details{named}><summary>{title}</summary><div class='in'>{body}</div></details>"


# ---------------------------------------------------------------- numbers, words and times


def count(n: int, one: str, many: str = "") -> str:
    """ "1 claim", "1,954 messages": a number and its noun. many: when it is not `one` and an s."""
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def listed(words: Iterable[str], last: str = "and") -> str:
    """ "C05", "C05 and C16", "C05, C16 and D03"."""
    each = list(words)
    if len(each) < 2:
        return "".join(each)
    return f"{', '.join(each[:-1])} {last} {each[-1]}"


def were_made(what: Iterable[str]) -> str:
    """ "2 evidence decisions were made": what ui/pages.py decided_since found, under nobody's
    name, since another expert than the one signed in may have made them; "" for nothing."""
    each = list(what)
    if not each:
        return ""
    one = len(each) == 1 and each[0].split(" ")[0] in ("1", "a", "an")
    said = f"{listed(each)} {'was' if one else 'were'} made"
    return said[:1].upper() + said[1:]


def _read(at: datetime | str | None) -> datetime | None:
    if isinstance(at, datetime):
        return at
    try:
        return parse_utc(at)
    except UNREAD:
        return None


def _here(at: datetime | str | None) -> datetime | None:
    dt = _read(at)
    return here(dt) if dt is not None else None


def clock(at: datetime | str | None, *, seconds: bool = True) -> str:
    """A time Mabillon itself stored, on this computer's clock and in reading words: "Dec 24,
    2026, 7:00:49 PM". Plain text. The logs print UTC beside it (utc()). Never for a record's
    time, which is told on its phone's clock (ui/records.py)."""
    dt = _here(at)
    if dt is None:
        return str(at or "")
    hms = f"{dt.hour % 12 or 12}:{dt:%M:%S}" if seconds else f"{dt.hour % 12 or 12}:{dt:%M}"
    return f"{day(dt)}, {hms} {'AM' if dt.hour < 12 else 'PM'}"


def day(at: datetime | str | None) -> str:
    """The day a time falls on, on this computer's clock: "Dec 24, 2026". Plain text."""
    dt = _here(at)
    if dt is None:
        return str(at or "")
    return f"{MONTHS[dt.month - 1]} {dt.day}, {dt.year}"


def utc(at: datetime | str | None) -> str:
    """The same time in UTC, as the logs keep it: "2026-12-25 00:00:49 UTC". Plain text."""
    dt = _read(at)
    if dt is None:
        return str(at or "")
    return f"{dt.astimezone(UTC):%Y-%m-%d %H:%M:%S} UTC"
